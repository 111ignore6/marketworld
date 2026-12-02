//! Safe bounded integer packing for MWARCH/MWNEXT v1.
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

mod columns;

const MAX_ROWS: usize = 16384;

fn size(count: usize, width: usize) -> PyResult<usize> {
    if count > MAX_ROWS || width > 65 {
        return Err(PyValueError::new_err("invalid packed shape"));
    }
    Ok((count * width).div_ceil(8))
}

#[pyfunction]
fn pack(values: Vec<u128>, width: usize) -> PyResult<Vec<u8>> {
    let length = size(values.len(), width)?;
    let mut output = Vec::with_capacity(length);
    let limit = 1u128 << width;
    let mut acc = 0u128;
    let mut used = 0usize;
    for value in values {
        if value >= limit {
            return Err(PyValueError::new_err("value exceeds bit width"));
        }
        acc |= value << used;
        used += width;
        while used >= 8 {
            output.push(acc as u8);
            acc >>= 8;
            used -= 8;
        }
    }
    if used != 0 {
        output.push(acc as u8);
    }
    Ok(output)
}

#[pyfunction]
fn unpack(data: &[u8], count: usize, width: usize) -> PyResult<Vec<u128>> {
    if data.len() != size(count, width)? {
        return Err(PyValueError::new_err("invalid packed length"));
    }
    // The exact format is unchanged. Wide values benefit from word loads
    // rather than a byte-at-a-time accumulator. Retain the narrow path.
    if width == 0 {
        return Ok(vec![0; count]);
    }
    if width >= 16 {
        return unpack_wide(data, count, width);
    }
    let mut values = Vec::with_capacity(count);
    let mask = (1u128 << width) - 1;
    let mut acc = 0u128;
    let (mut used, mut pos) = (0usize, 0usize);
    for _ in 0..count {
        while used < width {
            let byte = data
                .get(pos)
                .ok_or_else(|| PyValueError::new_err("truncated packed data"))?;
            acc |= u128::from(*byte) << used;
            pos += 1;
            used += 8;
        }
        values.push(acc & mask);
        acc >>= width;
        used -= width;
    }
    if acc != 0 {
        return Err(PyValueError::new_err("nonzero padding bits"));
    }
    Ok(values)
}


// The length is already bounded and exact at the public entry point.
// No unaligned pointer casts, unsafe loads, or reads past the input slice.
fn unpack_wide(data: &[u8], count: usize, width: usize) -> PyResult<Vec<u128>> {
    let tail = count * width % 8;
    if tail != 0 && data.last().is_some_and(|last| *last >> tail != 0) {
        return Err(PyValueError::new_err("nonzero padding bits"));
    }
    // Aligned common widths admit a simple fixed-stride loop.
    match width {
        16 => return Ok(data.chunks_exact(2).map(|b| {
            u128::from(u16::from_le_bytes([b[0], b[1]]))
        }).collect()),
        32 => return Ok(data.chunks_exact(4).map(|b| {
            u128::from(u32::from_le_bytes([b[0], b[1], b[2], b[3]]))
        }).collect()),
        64 => return Ok(data.chunks_exact(8).map(|b| {
            u128::from(u64::from_le_bytes(
                [b[0], b[1], b[2], b[3], b[4], b[5], b[6], b[7]]
            ))
        }).collect()),
        _ => {}
    }
    let mask = (1u128 << width) - 1;
    let mut values = Vec::with_capacity(count);
    let mut bit = 0usize;
    for _ in 0..count {
        let pos = bit / 8;
        let shift = bit % 8;
        let remaining = &data[pos..];
        let lo = if remaining.len() >= 8 {
            u64::from_le_bytes(
                [remaining[0], remaining[1], remaining[2], remaining[3],
                 remaining[4], remaining[5], remaining[6], remaining[7]]
            )
        } else {
            let mut tail_bytes = [0u8; 8];
            tail_bytes[..remaining.len()].copy_from_slice(remaining);
            u64::from_le_bytes(tail_bytes)
        };
        let hi = if width + shift > 64 {
            // width + shift <= 72: at most one extra byte.
            u128::from(remaining[8])
        } else {
            0
        };
        values.push(((u128::from(lo) | (hi << 64)) >> shift) & mask);
        bit += width;
    }
    Ok(values)
}


// MWPLI1 packed locator; same format as Python, with no unchecked memory access.
const LOCATOR_HEADER: usize = 22;
const LOCATOR_MAX_ROWS: usize = 10_000_000;
const LOCATOR_MAX_SEQUENCE: u64 = (1u64 << 63) - 1;

fn locator_error(message: &'static str) -> PyErr {
    PyValueError::new_err(message)
}

struct LocatorView<'a> {
    data: &'a [u8],
    prefix: usize,
    width: usize,
    count: usize,
    maximum: u64,
    buckets: usize,
    start: usize,
    stride: usize,
}

fn big_endian(data: &[u8]) -> u64 {
    data.iter().fold(0u64, |value, byte| (value << 8) | u64::from(*byte))
}

impl<'a> LocatorView<'a> {
    fn open(data: &'a [u8]) -> PyResult<Self> {
        if data.len() < LOCATOR_HEADER || &data[..8] != b"MWPLI1\0\0" {
            return Err(locator_error("invalid locator header"));
        }
        let prefix = usize::from(data[8]);
        let width = usize::from(data[9]);
        let count = big_endian(&data[10..14]) as usize;
        let maximum = big_endian(&data[14..22]);
        if count > LOCATOR_MAX_ROWS || maximum > LOCATOR_MAX_SEQUENCE {
            return Err(locator_error("invalid locator dimensions"));
        }
        let wanted_width = ((64 - maximum.leading_zeros() as usize).div_ceil(8)).max(1);
        let wanted_prefix = (0usize..=2).min_by_key(|p| {
            count * (8 - *p + wanted_width) + 4 * ((1usize << (8 * *p)) + 1)
        }).unwrap_or(0);
        if prefix != wanted_prefix || width != wanted_width {
            return Err(locator_error("invalid locator layout"));
        }
        let buckets = 1usize << (8 * prefix);
        let start = LOCATOR_HEADER + 4 * (buckets + 1);
        let stride = 8 - prefix + width;
        if data.len() != start + count * stride {
            return Err(locator_error("invalid locator length"));
        }
        let view = Self { data, prefix, width, count, maximum, buckets, start, stride };
        if view.offset(0) != 0 || view.offset(buckets) != count {
            return Err(locator_error("invalid locator directory endpoints"));
        }
        Ok(view)
    }

    fn offset(&self, bucket: usize) -> usize {
        let pos = LOCATOR_HEADER + bucket * 4;
        big_endian(&self.data[pos..pos + 4]) as usize
    }

    fn record(&self, index: usize) -> &'a [u8] {
        let pos = self.start + index * self.stride;
        &self.data[pos..pos + self.stride]
    }

    fn validate(&self) -> PyResult<()> {
        let mut low = 0;
        for bucket in 0..self.buckets {
            let high = self.offset(bucket + 1);
            if low > high || high > self.count {
                return Err(locator_error("invalid locator bucket range"));
            }
            let mut previous: Option<&[u8]> = None;
            for index in low..high {
                let row = self.record(index);
                let seq = big_endian(&row[self.stride - self.width..]);
                if seq == 0 || seq > self.maximum || previous.is_some_and(|p| row <= p) {
                    return Err(locator_error("invalid locator order or sequence"));
                }
                previous = Some(row);
            }
            low = high;
        }
        if low != self.count {
            return Err(locator_error("invalid locator directory coverage"));
        }
        Ok(())
    }

    fn candidates(&self, fp: &[u8], limit: usize) -> PyResult<Vec<u64>> {
        if fp.len() != 8 || !(1..=4096).contains(&limit) {
            return Err(locator_error("invalid fingerprint query"));
        }
        let bucket = big_endian(&fp[..self.prefix]) as usize;
        let suffix = &fp[self.prefix..];
        let mut lo = self.offset(bucket);
        let stop = self.offset(bucket + 1);
        if lo > stop || stop > self.count {
            return Err(locator_error("invalid locator bucket range"));
        }
        let mut hi = stop;
        while lo < hi {
            let mid = lo + (hi - lo) / 2;
            if &self.record(mid)[..suffix.len()] < suffix {
                lo = mid + 1;
            } else {
                hi = mid;
            }
        }
        let mut result = Vec::new();
        while lo < stop {
            let row = self.record(lo);
            if &row[..suffix.len()] != suffix {
                break;
            }
            if result.len() == limit {
                return Err(locator_error("locator collision bucket exceeds query bound"));
            }
            let sequence = big_endian(&row[suffix.len()..]);
            if sequence == 0 || sequence > self.maximum
                || result.last().is_some_and(|last| sequence <= *last)
            {
                return Err(locator_error("invalid locator sequence"));
            }
            result.push(sequence);
            lo += 1;
        }
        Ok(result)
    }
}

#[pyfunction]
fn validate_locator(data: &[u8]) -> PyResult<()> {
    LocatorView::open(data)?.validate()
}

// The Python wrapper only calls this for immutable bytes previously admitted.
// Independently bound all accesses, but do not scan the whole index per batch.
#[pyfunction]
fn locator_candidates(data: &[u8], queries: Vec<Vec<u8>>, limit: usize) -> PyResult<Vec<Vec<u64>>> {
    if queries.len() > 4096 || !(1..=4096).contains(&limit) {
        return Err(locator_error("invalid locator batch dimensions"));
    }
    let view = LocatorView::open(data)?;
    let mut output = Vec::with_capacity(queries.len());
    let mut total = 0usize;
    for fp in queries {
        let candidates = view.candidates(&fp, limit)?;
        total += candidates.len();
        if total > 65536 {
            return Err(locator_error("locator batch result budget exceeded"));
        }
        output.push(candidates);
    }
    Ok(output)
}

#[pymodule]
fn marketworld_block_kernel(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add("WIRE_VERSION", 1)?;
    module.add("BLOCK_API", 2)?;
    module.add("LOCATOR_API", 1)?;
    module.add_function(wrap_pyfunction!(validate_locator, module)?)?;
    module.add_function(wrap_pyfunction!(locator_candidates, module)?)?;
    module.add_function(wrap_pyfunction!(columns::encode_columns, module)?)?;
    module.add_function(wrap_pyfunction!(columns::decode_columns, module)?)?;
    module.add_function(wrap_pyfunction!(pack, module)?)?;
    module.add_function(wrap_pyfunction!(unpack, module)?)?;
    Ok(())
}

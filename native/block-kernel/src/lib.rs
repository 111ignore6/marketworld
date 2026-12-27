//! Safe bounded integer packing for MWARCH/MWNEXT v1.
use pyo3::exceptions::{PyTypeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyInt};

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
        16 => {
            return Ok(data
                .chunks_exact(2)
                .map(|b| u128::from(u16::from_le_bytes([b[0], b[1]])))
                .collect())
        }
        32 => {
            return Ok(data
                .chunks_exact(4)
                .map(|b| u128::from(u32::from_le_bytes([b[0], b[1], b[2], b[3]])))
                .collect())
        }
        64 => {
            return Ok(data
                .chunks_exact(8)
                .map(|b| {
                    u128::from(u64::from_le_bytes([
                        b[0], b[1], b[2], b[3], b[4], b[5], b[6], b[7],
                    ]))
                })
                .collect())
        }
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
            u64::from_le_bytes([
                remaining[0],
                remaining[1],
                remaining[2],
                remaining[3],
                remaining[4],
                remaining[5],
                remaining[6],
                remaining[7],
            ])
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

// MWPLI1/2 packed locator; same format as Python, with bounded checked access.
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
    fingerprint_bytes: usize,
    count: usize,
    maximum: u64,
    buckets: usize,
    start: usize,
    stride: usize,
}

fn locator_layout(count: usize, maximum: u64, fingerprint_bytes: usize) -> (usize, usize) {
    let width = (((64 - maximum.leading_zeros() as usize).div_ceil(8)).max(1)).min(8);
    let prefix = (0usize..=2)
        .min_by_key(|p| count * (fingerprint_bytes - *p + width) + 4 * ((1usize << (8 * *p)) + 1))
        .unwrap_or(0);
    (prefix, width)
}

fn locator_magic(fingerprint_bytes: usize) -> &'static [u8; 8] {
    if fingerprint_bytes == 4 {
        b"MWPLI2\0\0"
    } else {
        b"MWPLI1\0\0"
    }
}

fn put_u32(output: &mut [u8], position: usize, value: usize) {
    output[position..position + 4].copy_from_slice(&(value as u32).to_be_bytes());
}

fn write_locator_header(
    output: &mut [u8],
    prefix: usize,
    width: usize,
    count: usize,
    maximum: u64,
    fingerprint_bytes: usize,
) {
    output[..8].copy_from_slice(locator_magic(fingerprint_bytes));
    output[8] = prefix as u8;
    output[9] = width as u8;
    output[10..14].copy_from_slice(&(count as u32).to_be_bytes());
    output[14..22].copy_from_slice(&maximum.to_be_bytes());
}

fn big_endian(data: &[u8]) -> u64 {
    data.iter()
        .fold(0u64, |value, byte| (value << 8) | u64::from(*byte))
}

impl<'a> LocatorView<'a> {
    fn open(data: &'a [u8]) -> PyResult<Self> {
        if data.len() < LOCATOR_HEADER {
            return Err(locator_error("invalid locator header"));
        }
        let fingerprint_bytes = match &data[..8] {
            b"MWPLI1\0\0" => 8,
            b"MWPLI2\0\0" => 4,
            _ => return Err(locator_error("invalid locator header")),
        };
        let prefix = usize::from(data[8]);
        let width = usize::from(data[9]);
        let count = big_endian(&data[10..14]) as usize;
        let maximum = big_endian(&data[14..22]);
        if count > LOCATOR_MAX_ROWS || maximum > LOCATOR_MAX_SEQUENCE {
            return Err(locator_error("invalid locator dimensions"));
        }
        let (wanted_prefix, wanted_width) = locator_layout(count, maximum, fingerprint_bytes);
        if prefix != wanted_prefix || width != wanted_width {
            return Err(locator_error("invalid locator layout"));
        }
        let buckets = 1usize << (8 * prefix);
        let start = LOCATOR_HEADER + 4 * (buckets + 1);
        let stride = fingerprint_bytes - prefix + width;
        if data.len() != start + count * stride {
            return Err(locator_error("invalid locator length"));
        }
        let view = Self {
            data,
            prefix,
            width,
            fingerprint_bytes,
            count,
            maximum,
            buckets,
            start,
            stride,
        };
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
        if fp.len() != self.fingerprint_bytes || !(1..=4096).contains(&limit) {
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
                return Err(locator_error(
                    "locator collision bucket exceeds query bound",
                ));
            }
            let sequence = big_endian(&row[suffix.len()..]);
            if sequence == 0
                || sequence > self.maximum
                || result.last().is_some_and(|last| sequence <= *last)
            {
                return Err(locator_error("invalid locator sequence"));
            }
            result.push(sequence);
            lo += 1;
        }
        Ok(result)
    }

    fn contains(&self, fp: &[u8], sequence: u64, limit: usize) -> PyResult<bool> {
        if fp.len() != self.fingerprint_bytes || !(1..=4096).contains(&limit) {
            return Err(locator_error("invalid fingerprint query"));
        }
        if sequence == 0 || sequence > self.maximum {
            return Ok(false);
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
        let first = lo;
        hi = stop;
        while lo < hi {
            let mid = lo + (hi - lo) / 2;
            if &self.record(mid)[..suffix.len()] <= suffix {
                lo = mid + 1;
            } else {
                hi = mid;
            }
        }
        let end = lo;
        if end - first > limit {
            return Err(locator_error(
                "locator collision bucket exceeds query bound",
            ));
        }
        let wanted = sequence.to_be_bytes();
        let encoded = &wanted[8 - self.width..];
        lo = first;
        hi = end;
        while lo < hi {
            let mid = lo + (hi - lo) / 2;
            if &self.record(mid)[suffix.len()..] < encoded {
                lo = mid + 1;
            } else {
                hi = mid;
            }
        }
        Ok(lo < end && &self.record(lo)[suffix.len()..] == encoded)
    }
}

#[pyfunction]
fn validate_locator(data: &[u8]) -> PyResult<()> {
    LocatorView::open(data)?.validate()
}

#[pyfunction]
fn encode_locator<'py>(
    py: Python<'py>,
    rows: &Bound<'py, PyAny>,
    count: usize,
    maximum: u64,
    fingerprint_bytes: usize,
) -> PyResult<Bound<'py, PyBytes>> {
    if count > LOCATOR_MAX_ROWS
        || maximum > LOCATOR_MAX_SEQUENCE
        || !(fingerprint_bytes == 4 || fingerprint_bytes == 8)
    {
        return Err(locator_error("invalid locator dimensions"));
    }
    let (prefix, width) = locator_layout(count, maximum, fingerprint_bytes);
    let buckets = 1usize << (8 * prefix);
    let start = LOCATOR_HEADER + 4 * (buckets + 1);
    let stride = fingerprint_bytes - prefix + width;
    let total = start
        .checked_add(
            count
                .checked_mul(stride)
                .ok_or_else(|| locator_error("invalid locator dimensions"))?,
        )
        .ok_or_else(|| locator_error("invalid locator dimensions"))?;

    PyBytes::new_with(py, total, |output| {
        write_locator_header(output, prefix, width, count, maximum, fingerprint_bytes);
        let mut seen = 0usize;
        let mut boundary = 0usize;
        let mut previous_fingerprint = [0u8; 8];
        let mut previous_sequence = 0u64;
        for row in rows
            .try_iter()
            .map_err(|_| PyTypeError::new_err("locator rows must be iterable"))?
        {
            let row = row?;
            let mut pair = row
                .try_iter()
                .map_err(|_| PyTypeError::new_err("locator row must be iterable"))?;
            let fingerprint = pair
                .next()
                .ok_or_else(|| locator_error("invalid locator row"))??;
            let sequence = pair
                .next()
                .ok_or_else(|| locator_error("invalid locator row"))??;
            if pair.next().transpose()?.is_some() {
                return Err(locator_error("invalid locator row"));
            }
            if !fingerprint.is_exact_instance_of::<PyBytes>()
                || !sequence.is_exact_instance_of::<PyInt>()
            {
                return Err(locator_error("invalid locator row"));
            }
            let fingerprint = fingerprint
                .downcast::<PyBytes>()
                .map_err(|_| locator_error("invalid locator row"))?
                .as_bytes();
            let sequence: i64 = sequence
                .extract()
                .map_err(|_| locator_error("invalid locator row"))?;
            if fingerprint.len() != fingerprint_bytes
                || sequence <= 0
                || sequence as u64 > maximum
                || seen >= count
            {
                return Err(locator_error("invalid locator row"));
            }
            let current_sequence = sequence as u64;
            if seen > 0 {
                let order = fingerprint.cmp(&previous_fingerprint[..fingerprint_bytes]);
                if order.is_lt() || (order.is_eq() && current_sequence <= previous_sequence) {
                    return Err(locator_error("locator rows must be strictly sorted"));
                }
            }
            let bucket = big_endian(&fingerprint[..prefix]) as usize;
            while boundary <= bucket {
                put_u32(output, LOCATOR_HEADER + 4 * boundary, seen);
                boundary += 1;
            }
            let position = start + seen * stride;
            let suffix = fingerprint_bytes - prefix;
            output[position..position + suffix].copy_from_slice(&fingerprint[prefix..]);
            let encoded_sequence = current_sequence.to_be_bytes();
            output[position + suffix..position + stride]
                .copy_from_slice(&encoded_sequence[8 - width..]);
            previous_fingerprint[..fingerprint_bytes].copy_from_slice(fingerprint);
            previous_sequence = current_sequence;
            seen += 1;
        }
        if seen != count {
            return Err(locator_error("locator row count mismatch"));
        }
        while boundary <= buckets {
            put_u32(output, LOCATOR_HEADER + 4 * boundary, seen);
            boundary += 1;
        }
        Ok(())
    })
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

#[pyfunction]
fn locator_contains_many(
    data: &[u8],
    queries: Vec<Vec<u8>>,
    sequences: Vec<u64>,
    limit: usize,
) -> PyResult<Vec<bool>> {
    if queries.len() > 4096 || queries.len() != sequences.len() || !(1..=4096).contains(&limit) {
        return Err(locator_error("invalid locator membership batch"));
    }
    let view = LocatorView::open(data)?;
    queries
        .iter()
        .zip(sequences)
        .map(|(fp, sequence)| view.contains(fp, sequence, limit))
        .collect()
}

struct LocatorCursor {
    index: usize,
    bucket: usize,
}

impl LocatorCursor {
    fn next(
        &mut self,
        view: &LocatorView<'_>,
        first_sequence: u64,
        last_sequence: u64,
    ) -> PyResult<Option<([u8; 8], u64)>> {
        while self.bucket < view.buckets && self.index >= view.offset(self.bucket + 1) {
            self.bucket += 1;
        }
        if self.index >= view.count {
            return Ok(None);
        }
        if self.bucket >= view.buckets
            || self.index < view.offset(self.bucket)
            || self.index >= view.offset(self.bucket + 1)
        {
            return Err(locator_error("invalid locator bucket range"));
        }
        let row = view.record(self.index);
        let suffix_bytes = view.fingerprint_bytes - view.prefix;
        let mut fingerprint = [0u8; 8];
        let bucket_bytes = (self.bucket as u64).to_be_bytes();
        fingerprint[..view.prefix].copy_from_slice(&bucket_bytes[8 - view.prefix..]);
        fingerprint[view.prefix..view.fingerprint_bytes].copy_from_slice(&row[..suffix_bytes]);
        let relative = big_endian(&row[suffix_bytes..]);
        if relative == 0 {
            return Err(locator_error("invalid locator sequence"));
        }
        let sequence = first_sequence + relative - 1;
        if sequence > last_sequence {
            return Err(locator_error("invalid locator sequence"));
        }
        self.index += 1;
        Ok(Some((fingerprint, sequence)))
    }
}

#[pyfunction]
fn merge_locator_segments<'py>(
    py: Python<'py>,
    segments: Vec<(Vec<u8>, u64, u64)>,
    fingerprint_bytes: usize,
) -> PyResult<Bound<'py, PyBytes>> {
    if segments.len() < 2
        || segments.len() > 16
        || !(fingerprint_bytes == 4 || fingerprint_bytes == 8)
    {
        return Err(locator_error("invalid locator merge dimensions"));
    }
    let mut views = Vec::with_capacity(segments.len());
    let first_sequence = segments[0].1;
    if first_sequence == 0 {
        return Err(locator_error("invalid locator segment range"));
    }
    let mut expected_first = first_sequence;
    let mut count = 0usize;
    for (data, first, last) in &segments {
        if *first != expected_first || *first > *last || *last > LOCATOR_MAX_SEQUENCE {
            return Err(locator_error("invalid locator segment range"));
        }
        let view = LocatorView::open(data)?;
        if view.fingerprint_bytes != fingerprint_bytes || view.maximum != last - first + 1 {
            return Err(locator_error("invalid locator segment shape"));
        }
        view.validate()?;
        count = count
            .checked_add(view.count)
            .ok_or_else(|| locator_error("invalid locator merge dimensions"))?;
        if count > LOCATOR_MAX_ROWS {
            return Err(locator_error("invalid locator merge dimensions"));
        }
        expected_first = last + 1;
        views.push(view);
    }
    let last_sequence = segments.last().unwrap().2;
    let maximum = last_sequence - first_sequence + 1;
    let (prefix, width) = locator_layout(count, maximum, fingerprint_bytes);
    let buckets = 1usize << (8 * prefix);
    let start = LOCATOR_HEADER + 4 * (buckets + 1);
    let stride = fingerprint_bytes - prefix + width;
    let total = start
        .checked_add(
            count
                .checked_mul(stride)
                .ok_or_else(|| locator_error("invalid locator merge dimensions"))?,
        )
        .ok_or_else(|| locator_error("invalid locator merge dimensions"))?;

    PyBytes::new_with(py, total, |output| {
        write_locator_header(output, prefix, width, count, maximum, fingerprint_bytes);
        let mut cursors: Vec<LocatorCursor> = (0..views.len())
            .map(|_| LocatorCursor {
                index: 0,
                bucket: 0,
            })
            .collect();
        let mut heads = Vec::with_capacity(views.len());
        for (index, view) in views.iter().enumerate() {
            heads.push(cursors[index].next(view, segments[index].1, segments[index].2)?);
        }
        let mut seen = 0usize;
        let mut boundary = 0usize;
        let mut previous_fingerprint = [0u8; 8];
        let mut previous_sequence = 0u64;
        while seen < count {
            let mut selected: Option<usize> = None;
            for index in 0..heads.len() {
                if heads[index].is_none() {
                    continue;
                }
                if let Some(previous) = selected {
                    let current_key = heads[index].unwrap();
                    let previous_key = heads[previous].unwrap();
                    let order = current_key.0[..fingerprint_bytes]
                        .cmp(&previous_key.0[..fingerprint_bytes])
                        .then(current_key.1.cmp(&previous_key.1));
                    if order.is_lt() {
                        selected = Some(index);
                    }
                } else {
                    selected = Some(index);
                }
            }
            let index = selected.ok_or_else(|| locator_error("locator row count mismatch"))?;
            let (fingerprint, sequence) = heads[index].unwrap();
            if seen > 0 {
                let order = fingerprint[..fingerprint_bytes]
                    .cmp(&previous_fingerprint[..fingerprint_bytes]);
                if order.is_lt() || (order.is_eq() && sequence <= previous_sequence) {
                    return Err(locator_error("locator rows must be strictly sorted"));
                }
            }
            let bucket = big_endian(&fingerprint[..prefix]) as usize;
            while boundary <= bucket {
                put_u32(output, LOCATOR_HEADER + 4 * boundary, seen);
                boundary += 1;
            }
            let position = start + seen * stride;
            let suffix = fingerprint_bytes - prefix;
            output[position..position + suffix]
                .copy_from_slice(&fingerprint[prefix..fingerprint_bytes]);
            let relative = sequence - first_sequence + 1;
            let encoded_sequence = relative.to_be_bytes();
            output[position + suffix..position + stride]
                .copy_from_slice(&encoded_sequence[8 - width..]);
            previous_fingerprint[..fingerprint_bytes]
                .copy_from_slice(&fingerprint[..fingerprint_bytes]);
            previous_sequence = sequence;
            seen += 1;
            heads[index] =
                cursors[index].next(&views[index], segments[index].1, segments[index].2)?;
        }
        if heads.iter().any(Option::is_some) {
            return Err(locator_error("locator row count mismatch"));
        }
        while boundary <= buckets {
            put_u32(output, LOCATOR_HEADER + 4 * boundary, seen);
            boundary += 1;
        }
        Ok(())
    })
}

#[pymodule]
fn marketworld_block_kernel(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add("WIRE_VERSION", 1)?;
    module.add("BLOCK_API", 2)?;
    module.add("COMPACT_HEX_API", 1)?;
    module.add("COMPACT_HEX_ENCODE_API", 1)?;
    module.add("LOCATOR_API", 2)?;
    module.add_function(wrap_pyfunction!(encode_locator, module)?)?;
    module.add_function(wrap_pyfunction!(validate_locator, module)?)?;
    module.add_function(wrap_pyfunction!(locator_candidates, module)?)?;
    module.add_function(wrap_pyfunction!(locator_contains_many, module)?)?;
    module.add_function(wrap_pyfunction!(merge_locator_segments, module)?)?;
    module.add_function(wrap_pyfunction!(columns::encode_columns, module)?)?;
    module.add_function(wrap_pyfunction!(columns::decode_columns, module)?)?;
    module.add_function(wrap_pyfunction!(pack, module)?)?;
    module.add_function(wrap_pyfunction!(unpack, module)?)?;
    Ok(())
}

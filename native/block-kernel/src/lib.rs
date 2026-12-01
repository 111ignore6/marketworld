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

#[pymodule]
fn marketworld_block_kernel(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add("WIRE_VERSION", 1)?;
    module.add("BLOCK_API", 2)?;
    module.add_function(wrap_pyfunction!(columns::encode_columns, module)?)?;
    module.add_function(wrap_pyfunction!(columns::decode_columns, module)?)?;
    module.add_function(wrap_pyfunction!(pack, module)?)?;
    module.add_function(wrap_pyfunction!(unpack, module)?)?;
    Ok(())
}

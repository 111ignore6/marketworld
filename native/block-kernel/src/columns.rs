//! Whole-block native column codec. Same v1 bytes, no unsafe code.
use std::collections::{HashMap, HashSet};

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyBool, PyBytes, PyInt, PyString, PyTuple};

use crate::{pack, size, unpack, MAX_ROWS};

const MAX_RAW: usize = 64 * 1024 * 1024;
const MAX_COLUMNS: usize = 64;

fn invalid(message: &'static str) -> PyErr {
    PyValueError::new_err(message)
}

fn shape(rows: usize, columns: usize) -> PyResult<()> {
    if rows == 0 || rows > MAX_ROWS || columns == 0 || columns > MAX_COLUMNS {
        return Err(invalid("invalid column block shape"));
    }
    Ok(())
}

fn spend(total: &mut usize, amount: usize) -> PyResult<()> {
    *total = total
        .checked_add(amount)
        .ok_or_else(|| invalid("block size overflow"))?;
    if *total > MAX_RAW {
        return Err(invalid("expanded block exceeds input budget"));
    }
    Ok(())
}

fn compact_hex(bytes: &[u8], uppercase: bool) -> String {
    let alphabet = if uppercase {
        b"0123456789ABCDEF"
    } else {
        b"0123456789abcdef"
    };
    let mut value = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        value.push(char::from(alphabet[usize::from(*byte >> 4)]));
        value.push(char::from(alphabet[usize::from(*byte & 0x0f)]));
    }
    value
}

// Exactly Python's _hex_identifier eligibility. A 128-digit string has
// sixty-four packed bytes; digit-only identifiers select lowercase.
fn hex_identifier(value: &str) -> Option<(u8, [u8; 64])> {
    let input = value.as_bytes();
    if input.len() != 128 {
        return None;
    }
    let mut lower = false;
    let mut upper = false;
    let mut raw = [0u8; 64];
    for (i, &byte) in input.iter().enumerate() {
        let nibble = match byte {
            b'0'..=b'9' => byte - b'0',
            b'a'..=b'f' => {
                lower = true;
                byte - b'a' + 10
            }
            b'A'..=b'F' => {
                upper = true;
                byte - b'A' + 10
            }
            _ => return None,
        };
        if i % 2 == 0 {
            raw[i / 2] = nibble << 4;
        } else {
            raw[i / 2] |= nibble;
        }
    }
    let case = match (lower, upper) {
        (true, true) => 3,
        (false, true) => 2,
        _ => 1,
    };
    Some((case, raw))
}

fn compact_hex_column(values: &[Value]) -> PyResult<Option<Vec<u8>>> {
    let mut cases = Vec::with_capacity(values.len());
    let mut payload = Vec::new();
    let (mut lower, mut upper) = (false, false);
    for value in values {
        match value {
            Value::Null => cases.push(0u128),
            Value::Text(text) => match hex_identifier(text) {
                Some((case @ (1 | 2), raw)) => {
                    cases.push(u128::from(case));
                    payload.extend_from_slice(&raw);
                    lower |= case == 1;
                    upper |= case == 2;
                }
                _ => return Ok(None),
            },
            _ => return Ok(None),
        }
    }
    if payload.is_empty() {
        return Ok(None);
    }
    let mut out = Vec::new();
    if lower && upper {
        out.push(6);
        out.extend(pack(cases, 2)?);
    } else {
        out.push(if lower { 4 } else { 5 });
        let presence = cases
            .into_iter()
            .map(|case| if case != 0 { 1u128 } else { 0u128 })
            .collect();
        out.extend(pack(presence, 1)?);
    }
    out.extend(payload);
    Ok(Some(out))
}

#[derive(Clone, Debug, PartialEq, Eq, Hash)]
enum Value {
    Null,
    Int(i64),
    Text(String),
    Blob(Vec<u8>),
}

impl Value {
    fn from_py(value: &Bound<'_, PyAny>, budget: &mut usize) -> PyResult<Self> {
        if value.is_none() {
            spend(budget, 1)?;
            Ok(Self::Null)
        } else if value.is_instance_of::<PyInt>() && !value.is_instance_of::<PyBool>() {
            spend(budget, 9)?;
            Ok(Self::Int(value.extract()?))
        } else if value.is_instance_of::<PyString>() {
            spend(budget, 5 + 4 * value.len()?)?;
            Ok(Self::Text(value.extract()?))
        } else if let Ok(blob) = value.downcast::<PyBytes>() {
            spend(budget, 5 + blob.as_bytes().len())?;
            Ok(Self::Blob(blob.as_bytes().to_vec()))
        } else {
            Err(invalid("unsupported SQLite storage class"))
        }
    }

    fn wire_size(&self) -> usize {
        match self {
            Self::Null => 1,
            Self::Int(_) => 9,
            Self::Text(s) => 5 + s.len(),
            Self::Blob(b) => 5 + b.len(),
        }
    }

    fn input_size(&self) -> usize {
        match self {
            Self::Text(s) => 5 + 4 * s.chars().count(),
            _ => self.wire_size(),
        }
    }

    fn encoded_size(&self, compact: bool) -> usize {
        if compact {
            if let Self::Text(text) = self {
                if matches!(hex_identifier(text), Some((1 | 2, _))) {
                    return 65;
                }
            }
        }
        self.wire_size()
    }

    fn append(&self, out: &mut Vec<u8>, compact: bool) {
        match self {
            Self::Null => out.push(0),
            Self::Int(v) => {
                out.push(1);
                out.extend_from_slice(&v.to_be_bytes());
            }
            Self::Text(s) => {
                if compact {
                    if let Some((case @ (1 | 2), raw)) = hex_identifier(s) {
                        out.push(3 + case);
                        out.extend_from_slice(&raw);
                        return;
                    }
                }
                out.push(2);
                out.extend_from_slice(&(s.len() as u32).to_be_bytes());
                out.extend_from_slice(s.as_bytes());
            }
            Self::Blob(b) => {
                out.push(3);
                out.extend_from_slice(&(b.len() as u32).to_be_bytes());
                out.extend_from_slice(b);
            }
        }
    }

    fn python(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        Ok(match self {
            Self::Null => py.None(),
            Self::Int(v) => (*v).into_pyobject(py)?.into_any().unbind(),
            Self::Text(s) => PyString::new(py, s).into_any().unbind(),
            Self::Blob(b) => PyBytes::new(py, b).into_any().unbind(),
        })
    }
}

fn bits(values: &[u128]) -> usize {
    values
        .iter()
        .max()
        .map_or(0, |n| (128 - n.leading_zeros()) as usize)
}

fn zigzag(n: i128) -> u128 {
    if n >= 0 {
        (n * 2) as u128
    } else {
        (-n * 2 - 1) as u128
    }
}

fn encode_column(values: &[Value], compact: bool) -> PyResult<Vec<u8>> {
    if compact {
        if let Some(encoded) = compact_hex_column(values)? {
            // Python intentionally prioritizes the homogeneous compact
            // representation, even when a dictionary would be smaller.
            return Ok(encoded);
        }
    }
    let mut dictionary: HashMap<&Value, usize> = HashMap::new();
    let mut symbols = Vec::new();
    let mut ids = Vec::with_capacity(values.len());
    let mut plain = 1usize;
    let mut dictionary_bytes = 0usize;
    for value in values {
        plain += value.encoded_size(compact);
        let next = symbols.len();
        let id = *dictionary.entry(value).or_insert_with(|| {
            symbols.push(value);
            dictionary_bytes += value.encoded_size(compact);
            next
        });
        ids.push(id as u128);
    }
    let width = bits(&ids);
    let mut best = (plain, 0u8);
    let dict_size = 6 + dictionary_bytes + size(ids.len(), width)?;
    if dict_size < best.0 {
        best = (dict_size, 1);
    }

    let integers: Option<Vec<i64>> = values
        .iter()
        .map(|v| match v {
            Value::Int(n) => Some(*n),
            _ => None,
        })
        .collect();
    let mut offsets = Vec::new();
    let mut deltas = Vec::new();
    let mut base = 0i64;
    let mut first = 0i64;
    let (mut ow, mut dw) = (0usize, 0usize);
    if let Some(ints) = integers {
        base = *ints.iter().min().ok_or_else(|| invalid("empty column"))?;
        first = ints[0];
        offsets = ints
            .iter()
            .map(|n| (i128::from(*n) - i128::from(base)) as u128)
            .collect();
        deltas = ints
            .windows(2)
            .map(|w| zigzag(i128::from(w[1]) - i128::from(w[0])))
            .collect();
        ow = bits(&offsets);
        dw = bits(&deltas);
        let frame = 10 + size(offsets.len(), ow)?;
        let delta = 10 + size(deltas.len(), dw)?;
        if frame < best.0 {
            best = (frame, 2);
        }
        if delta < best.0 {
            best = (delta, 3);
        }
    }
    let mut out = Vec::with_capacity(best.0);
    out.push(best.1);
    match best.1 {
        0 => {
            for value in values {
                value.append(&mut out, compact);
            }
        }
        1 => {
            out.extend_from_slice(&(symbols.len() as u32).to_be_bytes());
            out.push(width as u8);
            for value in symbols {
                value.append(&mut out, compact);
            }
            out.extend(pack(ids, width)?);
        }
        2 => {
            out.push(ow as u8);
            out.extend_from_slice(&base.to_be_bytes());
            out.extend(pack(offsets, ow)?);
        }
        3 => {
            out.push(dw as u8);
            out.extend_from_slice(&first.to_be_bytes());
            out.extend(pack(deltas, dw)?);
        }
        _ => return Err(invalid("invalid encoder tag")),
    }
    if out.len() != best.0 {
        return Err(invalid("column size mismatch"));
    }
    Ok(out)
}

struct Reader<'a> {
    remaining: &'a [u8],
}

impl<'a> Reader<'a> {
    fn take(&mut self, n: usize) -> PyResult<&'a [u8]> {
        if n > self.remaining.len() {
            return Err(invalid("truncated field"));
        }
        let (head, tail) = self.remaining.split_at(n);
        self.remaining = tail;
        Ok(head)
    }
    fn byte(&mut self) -> PyResult<u8> {
        Ok(self.take(1)?[0])
    }
    fn u32(&mut self) -> PyResult<usize> {
        let b: [u8; 4] = self
            .take(4)?
            .try_into()
            .map_err(|_| invalid("truncated u32"))?;
        Ok(u32::from_be_bytes(b) as usize)
    }
    fn i64(&mut self) -> PyResult<i64> {
        let b: [u8; 8] = self
            .take(8)?
            .try_into()
            .map_err(|_| invalid("truncated i64"))?;
        Ok(i64::from_be_bytes(b))
    }
    fn scalar(&mut self, compact_hex_identifiers: bool) -> PyResult<Value> {
        match self.byte()? {
            0 => Ok(Value::Null),
            1 => Ok(Value::Int(self.i64()?)),
            2 => {
                let n = self.u32()?;
                let s = std::str::from_utf8(self.take(n)?).map_err(|_| invalid("invalid UTF-8"))?;
                Ok(Value::Text(s.to_owned()))
            }
            3 => {
                let n = self.u32()?;
                Ok(Value::Blob(self.take(n)?.to_vec()))
            }
            4 if compact_hex_identifiers => Ok(Value::Text(compact_hex(self.take(64)?, false))),
            5 if compact_hex_identifiers => Ok(Value::Text(compact_hex(self.take(64)?, true))),
            _ => Err(invalid("unknown scalar tag")),
        }
    }
    fn packed(&mut self, count: usize, width: usize) -> PyResult<Vec<u128>> {
        unpack(self.take(size(count, width)?)?, count, width)
    }
    fn finish(&self) -> PyResult<()> {
        if !self.remaining.is_empty() {
            return Err(invalid("trailing field bytes"));
        }
        Ok(())
    }
}

fn decode_column(
    py: Python<'_>,
    data: &[u8],
    count: usize,
    budget: &mut usize,
    compact_hex_identifiers: bool,
) -> PyResult<Vec<Py<PyAny>>> {
    let mut r = Reader { remaining: data };
    let tag = r.byte()?;
    let mut output = Vec::with_capacity(count);
    match tag {
        0 => {
            for _ in 0..count {
                let value = r.scalar(compact_hex_identifiers)?;
                spend(budget, value.input_size())?;
                output.push(value.python(py)?);
            }
        }
        1 => {
            let n = r.u32()?;
            let width = usize::from(r.byte()?);
            if n == 0 || n > count || width != bits(&[(n - 1) as u128]) {
                return Err(invalid("invalid dictionary size or width"));
            }
            let mut seen = HashSet::new();
            let mut symbols = Vec::with_capacity(n);
            for _ in 0..n {
                let value = r.scalar(compact_hex_identifiers)?;
                let cost = value.input_size();
                let obj = value.python(py)?;
                if !seen.insert(value) {
                    return Err(invalid("duplicate dictionary symbol"));
                }
                symbols.push((obj, cost));
            }
            for id in r.packed(count, width)? {
                let (obj, cost) = symbols
                    .get(id as usize)
                    .ok_or_else(|| invalid("invalid dictionary reference"))?;
                spend(budget, *cost)?;
                output.push(obj.clone_ref(py));
            }
        }
        2 | 3 => {
            let width = usize::from(r.byte()?);
            let mut base = i128::from(r.i64()?);
            spend(budget, 9 * count)?;
            if tag == 3 {
                output.push(Value::Int(base as i64).python(py)?);
            }
            for offset in r.packed(if tag == 2 { count } else { count - 1 }, width)? {
                let value = if tag == 2 {
                    base + offset as i128
                } else {
                    let delta = ((offset >> 1) as i128) ^ -((offset & 1) as i128);
                    base += delta;
                    base
                };
                let n = i64::try_from(value).map_err(|_| invalid("integer out of range"))?;
                output.push(Value::Int(n).python(py)?);
            }
        }
        4 | 5 if compact_hex_identifiers => {
            let present = r.packed(count, 1)?;
            if !present.contains(&1) {
                return Err(invalid("empty compact hex column"));
            }
            for is_present in present {
                if is_present == 0 {
                    spend(budget, 1)?;
                    output.push(Value::Null.python(py)?);
                } else {
                    spend(budget, 5 + 4 * 128)?;
                    output.push(Value::Text(compact_hex(r.take(64)?, tag == 5)).python(py)?);
                }
            }
        }
        6 if compact_hex_identifiers => {
            let cases = r.packed(count, 2)?;
            if cases.iter().any(|case| *case > 2) || !cases.contains(&1) || !cases.contains(&2) {
                return Err(invalid("invalid mixed-case hex column codes"));
            }
            for case in cases {
                match case {
                    0 => {
                        spend(budget, 1)?;
                        output.push(Value::Null.python(py)?);
                    }
                    1 | 2 => {
                        spend(budget, 5 + 4 * 128)?;
                        output.push(Value::Text(compact_hex(r.take(64)?, case == 2)).python(py)?);
                    }
                    _ => return Err(invalid("invalid mixed-case hex column codes")),
                }
            }
        }
        _ => return Err(invalid("unknown column encoding")),
    }
    r.finish()?;
    Ok(output)
}

#[pyfunction(signature = (rows, columns, compact_hex_identifiers=false))]
pub fn encode_columns<'py>(
    py: Python<'py>,
    rows: &Bound<'py, PyAny>,
    columns: usize,
    compact_hex_identifiers: bool,
) -> PyResult<Bound<'py, PyBytes>> {
    let n = rows.len()?;
    shape(n, columns)?;
    let mut budget = 5 * columns;
    let mut values: Vec<Vec<Value>> = (0..columns).map(|_| Vec::with_capacity(n)).collect();
    let mut actual = 0;
    for row in rows.try_iter()? {
        let row = row?;
        let tuple = row.downcast::<PyTuple>()?;
        if tuple.len() != columns || actual == n {
            return Err(invalid("invalid block shape"));
        }
        for (col, item) in values.iter_mut().zip(tuple.iter()) {
            col.push(Value::from_py(&item, &mut budget)?);
        }
        actual += 1;
    }
    if actual != n {
        return Err(invalid("invalid block row count"));
    }
    // All owned data has now crossed the boundary. Release the GIL during encoding.
    let out = py.allow_threads(move || -> PyResult<Vec<u8>> {
        let mut out = Vec::new();
        for column in values {
            let encoded = encode_column(&column, compact_hex_identifiers)?;
            out.extend_from_slice(&(encoded.len() as u32).to_be_bytes());
            out.extend(encoded);
        }
        if out.len() > MAX_RAW {
            return Err(invalid("block exceeds raw size limit"));
        }
        Ok(out)
    })?;
    Ok(PyBytes::new(py, &out))
}

#[pyfunction(signature = (data, count, columns, compact_hex_identifiers=false))]
pub fn decode_columns<'py>(
    py: Python<'py>,
    data: &[u8],
    count: usize,
    columns: usize,
    compact_hex_identifiers: bool,
) -> PyResult<Vec<Bound<'py, PyTuple>>> {
    shape(count, columns)?;
    if data.len() > MAX_RAW {
        return Err(invalid("invalid block size"));
    }
    let mut r = Reader { remaining: data };
    let mut budget = 5 * columns;
    let mut values = Vec::with_capacity(columns);
    for _ in 0..columns {
        let n = r.u32()?;
        values.push(decode_column(
            py,
            r.take(n)?,
            count,
            &mut budget,
            compact_hex_identifiers,
        )?);
    }
    r.finish()?;
    (0..count)
        .map(|i| PyTuple::new(py, values.iter().map(|c| c[i].bind(py))))
        .collect()
}

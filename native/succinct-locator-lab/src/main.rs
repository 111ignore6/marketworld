use epserde::prelude::*;
use ph::fmph::GOFunction;
use ph::phast::Function as PhastFunction;
use pleat::filter::StdRibbon;
use ptr_hash::hash::Xxh3Int;
use ptr_hash::{CompactPtrHash, DefaultPtrHash, PtrHashParams};
use serde::Serialize as SerdeSerialize;
use sha2::{Digest, Sha256};
use std::collections::HashSet;
use std::env;
use std::fs;
use std::io::Cursor;
use std::path::{Path, PathBuf};
use std::time::Instant;
use xorf::{BinaryFuse8, BinaryFuse8Ref, DmaSerializable, Filter, FilterRef, Xor8};

type Key = [u64; 2];
type Phast = PhastFunction<ph::fmph::Bits8>;
type PtrHashCandidate = DefaultPtrHash<Xxh3Int, u64>;
type CompactPtrHashCandidate = CompactPtrHash<Xxh3Int, u64>;

const MAGIC: &[u8; 8] = b"MWPHLAB1";
const FORMAT_VERSION: u8 = 1;
const HEADER_PREFIX_BYTES: usize = 42;
const HEADER_BYTES: usize = HEADER_PREFIX_BYTES + 32;
const MAX_ROWS: usize = 10_000_000;
const MAX_U24: u32 = (1 << 24) - 1;
const DEFAULT_REPEATS: usize = 5;
const QUERY_WINDOW_KEYS: usize = 512;
const ALGORITHM_PTR_HASH: u8 = 5;
const ALGORITHM_COMPACT_PTR_HASH: u8 = 6;

fn is_ptr_hash_algorithm(algorithm: u8) -> bool {
    matches!(algorithm, ALGORITHM_PTR_HASH | ALGORITHM_COMPACT_PTR_HASH)
}

#[derive(SerdeSerialize)]
struct Report {
    schema: &'static str,
    rows: usize,
    repeats: usize,
    query_window_keys: usize,
    key_model: &'static str,
    adversarial_query_model: &'static str,
    packed_v13_reference_bytes: usize,
    packed_v13_fingerprint_bits: u8,
    exact_check_model: &'static str,
    ptr_hash_artifact_scope: &'static str,
    candidates: Vec<CandidateReport>,
}

#[derive(SerdeSerialize)]
struct CandidateReport {
    name: &'static str,
    function_bytes: usize,
    filter_bytes: usize,
    sequence_payload_bytes: usize,
    outer_frame_bytes: usize,
    total_locator_bytes: usize,
    bytes_per_action: f64,
    bits_per_action: f64,
    reduction_vs_packed_v13_percent: f64,
    build_seconds: f64,
    slot_map_seconds: f64,
    library_serialize_roundtrip_seconds: f64,
    artifact_write_validate_seconds: f64,
    artifact_validation_scope: &'static str,
    positive_query_median_ns: f64,
    positive_query_p95_window_ns: f64,
    positive_query_p99_window_ns: f64,
    negative_query_median_ns: f64,
    negative_query_p95_window_ns: f64,
    negative_query_p99_window_ns: f64,
    adversarial_negative_query_median_ns: f64,
    adversarial_negative_query_p95_window_ns: f64,
    adversarial_negative_query_p99_window_ns: f64,
    false_negative_count: usize,
    exact_false_accept_count: usize,
    adversarial_exact_false_accept_count: usize,
    negative_candidate_checks_per_repeat: Vec<usize>,
    adversarial_candidate_checks_per_repeat: Vec<usize>,
}

struct QueryStats {
    positive_median_ns: f64,
    positive_p95_window_ns: f64,
    positive_p99_window_ns: f64,
    negative_median_ns: f64,
    negative_p95_window_ns: f64,
    negative_p99_window_ns: f64,
    adversarial_negative_median_ns: f64,
    adversarial_negative_p95_window_ns: f64,
    adversarial_negative_p99_window_ns: f64,
    false_negative_count: usize,
    exact_false_accept_count: usize,
    adversarial_exact_false_accept_count: usize,
    negative_candidate_checks_per_repeat: Vec<usize>,
    adversarial_candidate_checks_per_repeat: Vec<usize>,
}

fn splitmix64(mut value: u64) -> u64 {
    value = value.wrapping_add(0x9e37_79b9_7f4a_7c15);
    value = (value ^ (value >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
    value = (value ^ (value >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
    value ^ (value >> 31)
}

fn key_for(sequence: usize) -> Key {
    let sequence = sequence as u64;
    [
        splitmix64(sequence ^ 0xa076_1d64_78bd_642f),
        splitmix64(sequence ^ 0xe703_7ed1_a0b4_28db),
    ]
}

fn ptr_hash_key(key: &Key) -> u64 {
    splitmix64(key[0] ^ splitmix64(key[1]))
}

fn ptr_hash_keys(keys: &[Key]) -> Result<Vec<u64>, String> {
    let mut seen = HashSet::with_capacity(keys.len());
    let mut hashed = Vec::with_capacity(keys.len());
    for key in keys {
        let hashed_key = ptr_hash_key(key);
        if !seen.insert(hashed_key) {
            return Err("PtrHash 64-bit key digest collision; candidate rejected".to_owned());
        }
        hashed.push(hashed_key);
    }
    Ok(hashed)
}

fn miss_for(index: usize) -> Key {
    let index = index as u64;
    [
        splitmix64(index ^ 0x8ebc_6af0_9c88_c6e3),
        splitmix64(index ^ 0x5899_65cc_7537_4cc3),
    ]
}

fn miss_with_same_ptr_digest(key: &Key, index: usize) -> Key {
    let digest_input = key[0] ^ splitmix64(key[1]);
    let mut second = key[1].wrapping_add(index as u64).wrapping_add(1);
    loop {
        let miss = [digest_input ^ splitmix64(second), second];
        if miss != *key {
            return miss;
        }
        second = second.wrapping_add(1);
    }
}

fn keys_for(rows: usize) -> Result<(Vec<Key>, Vec<Key>, Vec<Key>), String> {
    let mut keys = Vec::with_capacity(rows);
    let mut misses = Vec::with_capacity(rows);
    let mut adversarial_misses = Vec::with_capacity(rows);
    let mut seen = HashSet::with_capacity(rows);
    for sequence in 1..=rows {
        let key = key_for(sequence);
        if !seen.insert(key) {
            return Err("synthetic key generator produced a duplicate".to_owned());
        }
        keys.push(key);
    }
    for index in 0..rows {
        let mut key = miss_for(index);
        while seen.contains(&key) {
            key[1] = key[1].wrapping_add(1);
        }
        seen.insert(key);
        misses.push(key);
    }
    for (index, key) in keys.iter().enumerate() {
        let mut miss = miss_with_same_ptr_digest(key, index);
        while seen.contains(&miss) {
            let digest_input = key[0] ^ splitmix64(key[1]);
            miss[1] = miss[1].wrapping_add(1);
            miss[0] = digest_input ^ splitmix64(miss[1]);
        }
        seen.insert(miss);
        adversarial_misses.push(miss);
    }
    Ok((keys, misses, adversarial_misses))
}

fn write_u24(target: &mut [u8], value: u32) -> Result<(), String> {
    if target.len() != 3 || value == 0 || value > MAX_U24 {
        return Err("sequence cannot be represented as unsigned 24-bit".to_owned());
    }
    target[0] = (value >> 16) as u8;
    target[1] = (value >> 8) as u8;
    target[2] = value as u8;
    Ok(())
}

fn read_u24(source: &[u8]) -> Result<u32, String> {
    if source.len() != 3 {
        return Err("invalid unsigned 24-bit sequence slice".to_owned());
    }
    Ok((u32::from(source[0]) << 16) | (u32::from(source[1]) << 8) | u32::from(source[2]))
}

fn sequence_at(slot_map: &[u8], slot: usize, rows: usize) -> Result<usize, String> {
    if slot >= rows {
        return Err("perfect hash returned an out-of-range slot".to_owned());
    }
    let start = slot.checked_mul(3).ok_or("slot byte offset overflow")?;
    let end = start.checked_add(3).ok_or("slot byte end overflow")?;
    let sequence = read_u24(slot_map.get(start..end).ok_or("slot map is truncated")?)? as usize;
    if sequence == 0 || sequence > rows {
        return Err("slot map sequence is outside the admitted range".to_owned());
    }
    Ok(sequence)
}

fn build_slot_map<F>(keys: &[Key], mut get_slot: F) -> Result<Vec<u8>, String>
where
    F: FnMut(&Key) -> Option<usize>,
{
    let rows = keys.len();
    let mut slot_map = vec![0; rows.checked_mul(3).ok_or("slot map size overflow")?];
    let mut occupied = vec![false; rows];
    for (index, key) in keys.iter().enumerate() {
        let slot = get_slot(key).ok_or("perfect hash omitted a source key")?;
        if slot >= rows || occupied[slot] {
            return Err("perfect hash slots are not a bijection".to_owned());
        }
        occupied[slot] = true;
        let start = slot * 3;
        write_u24(&mut slot_map[start..start + 3], (index + 1) as u32)?;
    }
    if occupied.iter().any(|value| !value) {
        return Err("perfect hash left an unfilled slot".to_owned());
    }
    Ok(slot_map)
}

fn exact_candidate(
    slot_map: &[u8],
    slot: usize,
    query: &Key,
    keys_by_sequence: &[Key],
) -> Result<bool, String> {
    let sequence = sequence_at(slot_map, slot, keys_by_sequence.len())?;
    Ok(keys_by_sequence[sequence - 1] == *query)
}

fn shuffled_order(rows: usize) -> Vec<usize> {
    let mut order: Vec<usize> = (0..rows).collect();
    let mut state = 0x243f_6a88_85a3_08d3_u64;
    for index in (1..rows).rev() {
        state = splitmix64(state.wrapping_add(index as u64));
        order.swap(index, (state as usize) % (index + 1));
    }
    order
}

fn median(mut values: Vec<f64>) -> f64 {
    values.sort_by(f64::total_cmp);
    values[values.len() / 2]
}

fn percentile(values: &[f64], percentile: f64) -> f64 {
    let mut sorted = values.to_vec();
    sorted.sort_by(f64::total_cmp);
    let index = ((sorted.len() as f64 * percentile).ceil() as usize)
        .saturating_sub(1)
        .min(sorted.len() - 1);
    sorted[index]
}

struct QueryPass {
    median_ns: f64,
    window_ns_per_key: Vec<f64>,
    candidate_checks: usize,
    exact_matches: usize,
}

fn timed_query_pass<F, G>(
    input: &[Key],
    stored_keys: &[Key],
    order: &[usize],
    offset: usize,
    slot_map: &[u8],
    mut get_slot: F,
    mut exact: G,
) -> Result<QueryPass, String>
where
    F: FnMut(&Key) -> Option<usize>,
    G: FnMut(&[u8], usize, &Key, &[Key]) -> Result<bool, String>,
{
    let started = Instant::now();
    let mut window_ns_per_key = Vec::with_capacity(input.len().div_ceil(QUERY_WINDOW_KEYS));
    let mut candidate_checks = 0;
    let mut exact_matches = 0;
    for window_start in (0..input.len()).step_by(QUERY_WINDOW_KEYS) {
        let window_end = (window_start + QUERY_WINDOW_KEYS).min(input.len());
        let window_started = Instant::now();
        for step in window_start..window_end {
            let key = &input[order[(step + offset) % input.len()]];
            if let Some(slot) = get_slot(key) {
                candidate_checks += 1;
                if exact(slot_map, slot, key, stored_keys)? {
                    exact_matches += 1;
                }
            }
        }
        window_ns_per_key.push(
            window_started.elapsed().as_secs_f64() * 1_000_000_000.0
                / (window_end - window_start) as f64,
        );
    }
    Ok(QueryPass {
        median_ns: started.elapsed().as_secs_f64() * 1_000_000_000.0 / input.len() as f64,
        window_ns_per_key,
        candidate_checks,
        exact_matches,
    })
}

fn query_stats<F>(
    keys: &[Key],
    misses: &[Key],
    adversarial_misses: &[Key],
    order: &[usize],
    slot_map: &[u8],
    repeats: usize,
    mut get_slot: F,
) -> Result<QueryStats, String>
where
    F: FnMut(&Key) -> Option<usize>,
{
    let rows = keys.len();
    let mut positive_times = Vec::with_capacity(repeats);
    let mut negative_times = Vec::with_capacity(repeats);
    let mut adversarial_negative_times = Vec::with_capacity(repeats);
    let window_capacity = rows.div_ceil(QUERY_WINDOW_KEYS) * repeats;
    let mut positive_window_times = Vec::with_capacity(window_capacity);
    let mut negative_window_times = Vec::with_capacity(window_capacity);
    let mut adversarial_window_times = Vec::with_capacity(window_capacity);
    let mut false_negatives = 0;
    let mut false_accepts = 0;
    let mut adversarial_false_accepts = 0;
    let mut negative_checks = Vec::with_capacity(repeats);
    let mut adversarial_checks = Vec::with_capacity(repeats);
    for repeat in 0..repeats {
        let offset = repeat.wrapping_mul(rows / repeats.max(1));
        let positive = timed_query_pass(
            keys,
            keys,
            order,
            offset,
            slot_map,
            &mut get_slot,
            exact_candidate,
        )?;
        false_negatives += rows - positive.exact_matches;
        positive_times.push(positive.median_ns);
        positive_window_times.extend(positive.window_ns_per_key);
        if positive.exact_matches != rows {
            return Err("positive key batch did not recover every exact identity".to_owned());
        }

        let negative = timed_query_pass(
            misses,
            keys,
            order,
            offset,
            slot_map,
            &mut get_slot,
            exact_candidate,
        )?;
        false_accepts += negative.exact_matches;
        negative_times.push(negative.median_ns);
        negative_window_times.extend(negative.window_ns_per_key);
        negative_checks.push(negative.candidate_checks);

        let adversarial = timed_query_pass(
            adversarial_misses,
            keys,
            order,
            offset,
            slot_map,
            &mut get_slot,
            exact_candidate,
        )?;
        adversarial_false_accepts += adversarial.exact_matches;
        adversarial_negative_times.push(adversarial.median_ns);
        adversarial_window_times.extend(adversarial.window_ns_per_key);
        adversarial_checks.push(adversarial.candidate_checks);
    }
    if false_negatives != 0 || false_accepts != 0 || adversarial_false_accepts != 0 {
        return Err("exact locator guard rejected its correctness invariant".to_owned());
    }
    Ok(QueryStats {
        positive_median_ns: median(positive_times),
        positive_p95_window_ns: percentile(&positive_window_times, 0.95),
        positive_p99_window_ns: percentile(&positive_window_times, 0.99),
        negative_median_ns: median(negative_times),
        negative_p95_window_ns: percentile(&negative_window_times, 0.95),
        negative_p99_window_ns: percentile(&negative_window_times, 0.99),
        adversarial_negative_median_ns: median(adversarial_negative_times),
        adversarial_negative_p95_window_ns: percentile(&adversarial_window_times, 0.95),
        adversarial_negative_p99_window_ns: percentile(&adversarial_window_times, 0.99),
        false_negative_count: false_negatives,
        exact_false_accept_count: false_accepts,
        adversarial_exact_false_accept_count: adversarial_false_accepts,
        negative_candidate_checks_per_repeat: negative_checks,
        adversarial_candidate_checks_per_repeat: adversarial_checks,
    })
}

fn packed_locator_bytes(rows: usize) -> Result<usize, String> {
    if rows > u32::MAX as usize {
        return Err("packed locator row count exceeds its directory width".to_owned());
    }
    let maximum = rows as u64;
    let width = ((u64::BITS - maximum.leading_zeros()) as usize)
        .div_ceil(8)
        .max(1);
    let mut candidates = Vec::with_capacity(3);
    for prefix in 0..=2 {
        let buckets = 1_usize
            .checked_shl((8 * prefix) as u32)
            .ok_or("bucket overflow")?;
        let records = rows
            .checked_mul(4 - prefix + width)
            .ok_or("packed record size overflow")?;
        let directory = 4_usize
            .checked_mul(buckets + 1)
            .ok_or("packed directory size overflow")?;
        candidates.push((records + directory, prefix, buckets));
    }
    candidates.sort_by_key(|value| value.0);
    let (body, _, _) = candidates[0];
    22_usize
        .checked_add(body)
        .ok_or("packed locator size overflow".to_owned())
}

fn serialize_candidate(
    algorithm: u8,
    rows: usize,
    function: &[u8],
    filter: &[u8],
    sequence_map: &[u8],
) -> Result<Vec<u8>, String> {
    if rows == 0
        || rows > MAX_ROWS
        || rows > MAX_U24 as usize
        || sequence_map.len() != rows.checked_mul(3).ok_or("sequence map length overflow")?
    {
        return Err("invalid candidate dimensions or sequence map".to_owned());
    }
    let mut prefix = Vec::with_capacity(HEADER_PREFIX_BYTES);
    prefix.extend_from_slice(MAGIC);
    prefix.push(FORMAT_VERSION);
    prefix.push(algorithm);
    for value in [rows, function.len(), filter.len(), sequence_map.len()] {
        prefix.extend_from_slice(&(value as u64).to_le_bytes());
    }
    if prefix.len() != HEADER_PREFIX_BYTES {
        return Err("candidate header prefix size changed".to_owned());
    }
    let mut digest = Sha256::new();
    digest.update(&prefix);
    digest.update(function);
    digest.update(filter);
    digest.update(sequence_map);
    let digest = digest.finalize();
    let mut output = prefix;
    output.extend_from_slice(&digest);
    output.extend_from_slice(function);
    output.extend_from_slice(filter);
    output.extend_from_slice(sequence_map);
    Ok(output)
}

struct CandidateParts<'a> {
    algorithm: u8,
    rows: usize,
    function: &'a [u8],
    filter: &'a [u8],
    sequence_map: &'a [u8],
}

fn parse_candidate(bytes: &[u8]) -> Result<CandidateParts<'_>, String> {
    if bytes.len() < HEADER_BYTES || bytes.get(..8) != Some(MAGIC.as_slice()) {
        return Err("candidate header is absent or truncated".to_owned());
    }
    if bytes[8] != FORMAT_VERSION
        || !matches!(
            bytes[9],
            1 | 2 | 3 | 4 | ALGORITHM_PTR_HASH | ALGORITHM_COMPACT_PTR_HASH
        )
    {
        return Err("unsupported candidate format or algorithm".to_owned());
    }
    let mut lengths = [0_u64; 4];
    for (index, length) in lengths.iter_mut().enumerate() {
        let start = 10 + index * 8;
        let raw: [u8; 8] = bytes[start..start + 8]
            .try_into()
            .map_err(|_| "candidate length field is truncated")?;
        *length = u64::from_le_bytes(raw);
    }
    let rows = usize::try_from(lengths[0]).map_err(|_| "row count does not fit usize")?;
    if rows == 0 || rows > MAX_ROWS || rows > MAX_U24 as usize {
        return Err("candidate row count exceeds the configured bound".to_owned());
    }
    let function_len = usize::try_from(lengths[1]).map_err(|_| "function length overflow")?;
    let filter_len = usize::try_from(lengths[2]).map_err(|_| "filter length overflow")?;
    let map_len = usize::try_from(lengths[3]).map_err(|_| "sequence map length overflow")?;
    if map_len != rows.checked_mul(3).ok_or("sequence map length overflow")? {
        return Err("sequence map length differs from the row count".to_owned());
    }
    if filter_len > rows.saturating_mul(16).saturating_add(16) {
        return Err("filter exceeds its bounded storage budget".to_owned());
    }
    if (bytes[9] == 1 && filter_len != 0)
        || (bytes[9] == 2 && filter_len < 19)
        || (bytes[9] == 3 && filter_len < BinaryFuse8::DESCRIPTOR_LEN)
        || (bytes[9] == 4 && filter_len == 0)
        || (is_ptr_hash_algorithm(bytes[9]) && filter_len < BinaryFuse8::DESCRIPTOR_LEN)
    {
        return Err("filter payload does not match the candidate algorithm".to_owned());
    }
    let payload_len = function_len
        .checked_add(filter_len)
        .and_then(|value| value.checked_add(map_len))
        .ok_or("candidate payload length overflow")?;
    if HEADER_BYTES.checked_add(payload_len) != Some(bytes.len()) {
        return Err("candidate payload length does not match its header".to_owned());
    }
    let function_start = HEADER_BYTES;
    let filter_start = function_start + function_len;
    let map_start = filter_start + filter_len;
    let function = &bytes[function_start..filter_start];
    let filter = &bytes[filter_start..map_start];
    let sequence_map = &bytes[map_start..];
    let mut digest = Sha256::new();
    digest.update(&bytes[..HEADER_PREFIX_BYTES]);
    digest.update(function);
    digest.update(filter);
    digest.update(sequence_map);
    if digest.finalize().as_slice() != &bytes[HEADER_PREFIX_BYTES..HEADER_BYTES] {
        return Err("candidate SHA-256 integrity check failed".to_owned());
    }
    Ok(CandidateParts {
        algorithm: bytes[9],
        rows,
        function,
        filter,
        sequence_map,
    })
}

fn xor8_payload(filter: &Xor8) -> Result<Vec<u8>, String> {
    let block_length = u64::try_from(filter.block_length)
        .map_err(|_| "Xor8 block length does not fit its wire field")?;
    let mut bytes = Vec::with_capacity(16 + filter.fingerprints.len());
    bytes.extend_from_slice(&filter.seed.to_le_bytes());
    bytes.extend_from_slice(&block_length.to_le_bytes());
    bytes.extend_from_slice(&filter.fingerprints);
    Ok(bytes)
}

fn xor8_from_payload(bytes: &[u8]) -> Result<Xor8, String> {
    if bytes.len() < 16 {
        return Err("Xor8 payload is truncated".to_owned());
    }
    let seed = u64::from_le_bytes(bytes[..8].try_into().map_err(|_| "missing Xor8 seed")?);
    let raw_length =
        u64::from_le_bytes(bytes[8..16].try_into().map_err(|_| "missing Xor8 length")?);
    let block_length = usize::try_from(raw_length).map_err(|_| "Xor8 block length overflow")?;
    if block_length == 0
        || block_length > MAX_ROWS.saturating_mul(4)
        || bytes.len().saturating_sub(16) != block_length.saturating_mul(3)
    {
        return Err("Xor8 block length or fingerprint array is invalid".to_owned());
    }
    Ok(Xor8 {
        seed,
        block_length,
        fingerprints: bytes[16..].to_vec().into_boxed_slice(),
    })
}

fn binary_fuse8_payload(filter: &BinaryFuse8) -> Vec<u8> {
    let mut bytes = vec![0; BinaryFuse8::DESCRIPTOR_LEN];
    filter.dma_copy_descriptor_to(&mut bytes);
    bytes.extend_from_slice(filter.dma_fingerprints());
    bytes
}

fn ptr_hash_payload<T: Serialize>(function: &T) -> Result<Vec<u8>, String> {
    let mut bytes = Vec::new();
    // epserde uses trusted-input, platform-dependent bytes. Only data serialized
    // by this process is passed to its unsafe loader below.
    unsafe { function.serialize(&mut bytes) }
        .map_err(|error| format!("PtrHash serialization failed: {error}"))?;
    Ok(bytes)
}

fn ptr_hash_from_trusted_payload<T: Deserialize>(bytes: &[u8]) -> Result<T, String> {
    let mut cursor = Cursor::new(bytes);
    // This loader receives only the in-memory output of ptr_hash_payload;
    // external PtrHash artifacts are never deserialized.
    let function = unsafe { T::deserialize_full(&mut cursor) }
        .map_err(|error| format!("PtrHash trusted round-trip failed: {error}"))?;
    if cursor.position() as usize != bytes.len() {
        return Err("PtrHash payload has trailing or missing bytes".to_owned());
    }
    Ok(function)
}

fn validate_candidate_file(path: &Path) -> Result<(), String> {
    let bytes = fs::read(path).map_err(|error| format!("could not read candidate: {error}"))?;
    let parts = parse_candidate(&bytes)?;
    if is_ptr_hash_algorithm(parts.algorithm) {
        return Err(
            "PtrHash epserde files are trusted-input, platform-dependent artifacts; external loading is disabled"
                .to_owned(),
        );
    }
    let (keys, misses, adversarial_misses) = keys_for(parts.rows)?;
    let order = shuffled_order(parts.rows);
    validate_decoded_candidate(parts, &keys, &misses, &adversarial_misses, &order)
}

fn validate_decoded_candidate(
    parts: CandidateParts<'_>,
    keys: &[Key],
    misses: &[Key],
    adversarial_misses: &[Key],
    order: &[usize],
) -> Result<(), String> {
    let mut cursor = Cursor::new(parts.function);
    if parts.algorithm == 1 {
        let function: GOFunction = GOFunction::read(&mut cursor)
            .map_err(|error| format!("FMPHGO read failed: {error}"))?;
        if cursor.position() as usize != parts.function.len() || function.len() != parts.rows {
            return Err("FMPHGO payload dimensions differ".to_owned());
        }
        let _query = query_stats(
            keys,
            misses,
            adversarial_misses,
            order,
            parts.sequence_map,
            1,
            |key| function.get(key).map(|slot| slot as usize),
        )?;
    } else if parts.algorithm == 2 {
        let function =
            Phast::read(&mut cursor).map_err(|error| format!("PHast read failed: {error}"))?;
        if cursor.position() as usize != parts.function.len() {
            return Err("PHast payload has trailing or missing bytes".to_owned());
        }
        let filter = xor8_from_payload(parts.filter)?;
        let _query = query_stats(
            keys,
            misses,
            adversarial_misses,
            order,
            parts.sequence_map,
            1,
            |key| filter.contains(&key[0]).then(|| function.get(key)),
        )?;
    } else if parts.algorithm == 3 {
        let function =
            Phast::read(&mut cursor).map_err(|error| format!("PHast read failed: {error}"))?;
        if cursor.position() as usize != parts.function.len() {
            return Err("PHast payload has trailing or missing bytes".to_owned());
        }
        let (descriptor, fingerprints) = parts.filter.split_at(BinaryFuse8::DESCRIPTOR_LEN);
        let filter = BinaryFuse8Ref::from_dma(descriptor, fingerprints);
        let _query = query_stats(
            keys,
            misses,
            adversarial_misses,
            order,
            parts.sequence_map,
            1,
            |key| filter.contains(&key[0]).then(|| function.get(key)),
        )?;
    } else {
        let function =
            Phast::read(&mut cursor).map_err(|error| format!("PHast read failed: {error}"))?;
        if cursor.position() as usize != parts.function.len() {
            return Err("PHast payload has trailing or missing bytes".to_owned());
        }
        let filter = StdRibbon::<8>::from_bytes(parts.filter)
            .map_err(|error| format!("Ribbon decode failed: {error}"))?;
        let _query = query_stats(
            keys,
            misses,
            adversarial_misses,
            order,
            parts.sequence_map,
            1,
            |key| filter.contains(key[0]).then(|| function.get(key)),
        )?;
    }
    Ok(())
}

fn report_candidate(
    name: &'static str,
    rows: usize,
    packed_bytes: usize,
    function_bytes: &[u8],
    filter_bytes: &[u8],
    sequence_map: &[u8],
    build_seconds: f64,
    slot_map_seconds: f64,
    library_serialize_roundtrip_seconds: f64,
    query: QueryStats,
    artifact_path: &Path,
    algorithm: u8,
) -> Result<CandidateReport, String> {
    let artifact_started = Instant::now();
    let bytes = serialize_candidate(algorithm, rows, function_bytes, filter_bytes, sequence_map)?;
    parse_candidate(&bytes)?;
    fs::write(artifact_path, &bytes)
        .map_err(|error| format!("could not write candidate: {error}"))?;
    if is_ptr_hash_algorithm(algorithm) {
        let written = fs::read(artifact_path)
            .map_err(|error| format!("could not reread candidate: {error}"))?;
        if written != bytes {
            return Err("PtrHash artifact bytes changed after writing".to_owned());
        }
        parse_candidate(&written)?;
    } else {
        validate_candidate_file(artifact_path)?;
    }
    let artifact_write_validate_seconds = artifact_started.elapsed().as_secs_f64();
    let total = bytes.len();
    let frame = HEADER_BYTES;
    Ok(CandidateReport {
        name,
        function_bytes: function_bytes.len(),
        filter_bytes: filter_bytes.len(),
        sequence_payload_bytes: sequence_map.len(),
        outer_frame_bytes: frame,
        total_locator_bytes: total,
        bytes_per_action: total as f64 / rows as f64,
        bits_per_action: total as f64 * 8.0 / rows as f64,
        reduction_vs_packed_v13_percent: 100.0 * (packed_bytes as f64 - total as f64)
            / packed_bytes as f64,
        build_seconds,
        slot_map_seconds,
        library_serialize_roundtrip_seconds,
        artifact_write_validate_seconds,
        artifact_validation_scope: if is_ptr_hash_algorithm(algorithm) {
            "outer frame verified; exact key replay used same-process trusted epserde round-trip"
        } else {
            "saved artifact reopened, checksum-checked, and replayed against present and absent keys"
        },
        positive_query_median_ns: query.positive_median_ns,
        positive_query_p95_window_ns: query.positive_p95_window_ns,
        positive_query_p99_window_ns: query.positive_p99_window_ns,
        negative_query_median_ns: query.negative_median_ns,
        negative_query_p95_window_ns: query.negative_p95_window_ns,
        negative_query_p99_window_ns: query.negative_p99_window_ns,
        adversarial_negative_query_median_ns: query.adversarial_negative_median_ns,
        adversarial_negative_query_p95_window_ns: query.adversarial_negative_p95_window_ns,
        adversarial_negative_query_p99_window_ns: query.adversarial_negative_p99_window_ns,
        false_negative_count: query.false_negative_count,
        exact_false_accept_count: query.exact_false_accept_count,
        adversarial_exact_false_accept_count: query.adversarial_exact_false_accept_count,
        negative_candidate_checks_per_repeat: query.negative_candidate_checks_per_repeat,
        adversarial_candidate_checks_per_repeat: query.adversarial_candidate_checks_per_repeat,
    })
}

struct PtrHashScreenContext<'a> {
    keys: &'a [Key],
    misses: &'a [Key],
    adversarial_misses: &'a [Key],
    order: &'a [usize],
    ptr_keys: &'a [u64],
    ptr_key_build_seconds: f64,
    repeats: usize,
    packed_reference_bytes: usize,
    output: &'a Path,
}

fn report_ptr_hash_candidate<T, Build, Index>(
    screen: &PtrHashScreenContext<'_>,
    name: &'static str,
    algorithm: u8,
    build: Build,
    index: Index,
) -> Result<CandidateReport, String>
where
    T: Serialize + Deserialize,
    Build: FnOnce(&[u64]) -> Option<T>,
    Index: Fn(&T, &u64) -> usize,
{
    let rows = screen.keys.len();
    let build_started = Instant::now();
    let function = build(screen.ptr_keys)
        .ok_or_else(|| format!("{name} construction failed after its bounded retries"))?;
    let function_build_seconds = build_started.elapsed().as_secs_f64();

    let map_started = Instant::now();
    let slot_map = build_slot_map(screen.keys, |key| {
        Some(index(&function, &ptr_hash_key(key)))
    })?;
    let slot_map_seconds = map_started.elapsed().as_secs_f64();

    let filter_started = Instant::now();
    let filter = BinaryFuse8::try_from(screen.ptr_keys)
        .map_err(|error| format!("{name} BinaryFuse8 build failed: {error}"))?;
    let filter_build_seconds = filter_started.elapsed().as_secs_f64();
    for key in screen.ptr_keys {
        if !filter.contains(key) {
            return Err(format!(
                "{name} BinaryFuse8 filter returned a false negative"
            ));
        }
    }

    let function_serialize_started = Instant::now();
    let function_bytes = ptr_hash_payload(&function)?;
    drop(function);
    let reopened_function = ptr_hash_from_trusted_payload(&function_bytes)?;
    let function_serialize_seconds = function_serialize_started.elapsed().as_secs_f64();

    let filter_serialize_started = Instant::now();
    let filter_bytes = binary_fuse8_payload(&filter);
    drop(filter);
    let descriptor_end = BinaryFuse8::DESCRIPTOR_LEN;
    let reopened_filter = BinaryFuse8Ref::from_dma(
        &filter_bytes[..descriptor_end],
        &filter_bytes[descriptor_end..],
    );
    let filter_serialize_seconds = filter_serialize_started.elapsed().as_secs_f64();

    let query = query_stats(
        screen.keys,
        screen.misses,
        screen.adversarial_misses,
        screen.order,
        &slot_map,
        screen.repeats,
        |key| {
            let hashed_key = ptr_hash_key(key);
            reopened_filter
                .contains(&hashed_key)
                .then(|| index(&reopened_function, &hashed_key))
        },
    )?;

    report_candidate(
        name,
        rows,
        screen.packed_reference_bytes,
        &function_bytes,
        &filter_bytes,
        &slot_map,
        screen.ptr_key_build_seconds + function_build_seconds + filter_build_seconds,
        slot_map_seconds,
        function_serialize_seconds + filter_serialize_seconds,
        query,
        &screen.output.join(format!("{name}.bin")),
        algorithm,
    )
}

fn run(rows: usize, repeats: usize, output: &Path) -> Result<Report, String> {
    if rows == 0 || rows > MAX_ROWS || rows > MAX_U24 as usize || repeats == 0 || repeats > 25 {
        return Err("rows must be 1..10,000,000 and repeats must be 1..25".to_owned());
    }
    fs::create_dir_all(output)
        .map_err(|error| format!("could not create output folder: {error}"))?;
    let (keys, misses, adversarial_misses) = keys_for(rows)?;
    let order = shuffled_order(rows);
    let packed_bytes = packed_locator_bytes(rows)?;

    let started = Instant::now();
    let fmphgo = GOFunction::from_slice(&keys);
    let build_seconds = started.elapsed().as_secs_f64();
    let map_started = Instant::now();
    let fmphgo_map = build_slot_map(&keys, |key| fmphgo.get(key).map(|slot| slot as usize))?;
    let slot_map_seconds = map_started.elapsed().as_secs_f64();
    let serialization_started = Instant::now();
    let mut fmphgo_bytes = Vec::with_capacity(fmphgo.write_bytes());
    fmphgo
        .write(&mut fmphgo_bytes)
        .map_err(|error| format!("FMPHGO write failed: {error}"))?;
    let mut cursor = Cursor::new(fmphgo_bytes.as_slice());
    let fmphgo_reopened: GOFunction =
        GOFunction::read(&mut cursor).map_err(|error| format!("FMPHGO read failed: {error}"))?;
    if cursor.position() as usize != fmphgo_bytes.len() {
        return Err("FMPHGO serializer length differs".to_owned());
    }
    let serialization_roundtrip_seconds = serialization_started.elapsed().as_secs_f64();
    let fmphgo_query = query_stats(
        &keys,
        &misses,
        &adversarial_misses,
        &order,
        &fmphgo_map,
        repeats,
        |key| fmphgo_reopened.get(key).map(|slot| slot as usize),
    )?;
    let fmphgo_report = report_candidate(
        "ph-fmphgo",
        rows,
        packed_bytes,
        &fmphgo_bytes,
        &[],
        &fmphgo_map,
        build_seconds,
        slot_map_seconds,
        serialization_roundtrip_seconds,
        fmphgo_query,
        &output.join("ph-fmphgo.bin"),
        1,
    )?;
    drop(fmphgo_reopened);
    drop(fmphgo_map);
    drop(fmphgo_bytes);
    drop(fmphgo);

    let mph_started = Instant::now();
    let phast = Phast::from_vec_mt(keys.clone());
    let mph_build_seconds = mph_started.elapsed().as_secs_f64();
    let filter_keys_started = Instant::now();
    let filter_keys: Vec<u64> = keys.iter().map(|key| key[0]).collect();
    let filter_keys_seconds = filter_keys_started.elapsed().as_secs_f64();
    let xor8_build_started = Instant::now();
    let filter = Xor8::from(&filter_keys);
    let xor8_build_seconds = xor8_build_started.elapsed().as_secs_f64();
    for key in &keys {
        if !filter.contains(&key[0]) {
            return Err("Xor8 filter returned a false negative".to_owned());
        }
    }
    let map_started = Instant::now();
    let phast_map = build_slot_map(&keys, |key| Some(phast.get(key)))?;
    let slot_map_seconds = map_started.elapsed().as_secs_f64();
    let serialization_started = Instant::now();
    let mut phast_bytes = Vec::with_capacity(phast.write_bytes());
    phast
        .write(&mut phast_bytes)
        .map_err(|error| format!("PHast write failed: {error}"))?;
    let mut cursor = Cursor::new(phast_bytes.as_slice());
    let phast_reopened =
        Phast::read(&mut cursor).map_err(|error| format!("PHast read failed: {error}"))?;
    if cursor.position() as usize != phast_bytes.len() {
        return Err("PHast serializer length differs".to_owned());
    }
    let mph_serialization_seconds = serialization_started.elapsed().as_secs_f64();
    let xor8_serialization_started = Instant::now();
    let xor8_filter_bytes = xor8_payload(&filter)?;
    let reopened_filter = xor8_from_payload(&xor8_filter_bytes)?;
    let xor8_serialization_seconds = xor8_serialization_started.elapsed().as_secs_f64();
    let xor8_serialization_roundtrip_seconds =
        mph_serialization_seconds + xor8_serialization_seconds;
    let phast_query = query_stats(
        &keys,
        &misses,
        &adversarial_misses,
        &order,
        &phast_map,
        repeats,
        |key| {
            reopened_filter
                .contains(&key[0])
                .then(|| phast_reopened.get(key))
        },
    )?;
    let phast_report = report_candidate(
        "ph-phast-xor8",
        rows,
        packed_bytes,
        &phast_bytes,
        &xor8_filter_bytes,
        &phast_map,
        mph_build_seconds + filter_keys_seconds + xor8_build_seconds,
        slot_map_seconds,
        xor8_serialization_roundtrip_seconds,
        phast_query,
        &output.join("ph-phast-xor8.bin"),
        2,
    )?;

    drop(reopened_filter);
    drop(filter);
    drop(xor8_filter_bytes);
    let binary_fuse_build_started = Instant::now();
    let binary_fuse = BinaryFuse8::try_from(filter_keys.as_slice())
        .map_err(|error| format!("BinaryFuse8 build failed: {error}"))?;
    let binary_fuse_build_seconds = binary_fuse_build_started.elapsed().as_secs_f64();
    for key in &keys {
        if !binary_fuse.contains(&key[0]) {
            return Err("BinaryFuse8 filter returned a false negative".to_owned());
        }
    }
    let binary_fuse_serialization_started = Instant::now();
    let binary_fuse_filter_bytes = binary_fuse8_payload(&binary_fuse);
    let descriptor_end = BinaryFuse8::DESCRIPTOR_LEN;
    let reopened_binary_fuse = BinaryFuse8Ref::from_dma(
        &binary_fuse_filter_bytes[..descriptor_end],
        &binary_fuse_filter_bytes[descriptor_end..],
    );
    let binary_fuse_serialization_seconds =
        binary_fuse_serialization_started.elapsed().as_secs_f64();
    let binary_fuse_query = query_stats(
        &keys,
        &misses,
        &adversarial_misses,
        &order,
        &phast_map,
        repeats,
        |key| {
            reopened_binary_fuse
                .contains(&key[0])
                .then(|| phast_reopened.get(key))
        },
    )?;
    let binary_fuse_report = report_candidate(
        "ph-phast-binaryfuse8",
        rows,
        packed_bytes,
        &phast_bytes,
        &binary_fuse_filter_bytes,
        &phast_map,
        mph_build_seconds + filter_keys_seconds + binary_fuse_build_seconds,
        slot_map_seconds,
        mph_serialization_seconds + binary_fuse_serialization_seconds,
        binary_fuse_query,
        &output.join("ph-phast-binaryfuse8.bin"),
        3,
    )?;

    drop(reopened_binary_fuse);
    drop(binary_fuse_filter_bytes);
    drop(binary_fuse);
    let ribbon_build_started = Instant::now();
    let ribbon = StdRibbon::<8>::from_keys_pleated(&filter_keys)
        .map_err(|error| format!("Ribbon build failed: {error}"))?;
    let ribbon_build_seconds = ribbon_build_started.elapsed().as_secs_f64();
    let ribbon_serialization_started = Instant::now();
    let ribbon_bytes = ribbon.to_bytes();
    let reopened_ribbon = StdRibbon::<8>::from_bytes(&ribbon_bytes)
        .map_err(|error| format!("Ribbon reload failed: {error}"))?;
    let ribbon_serialization_seconds = ribbon_serialization_started.elapsed().as_secs_f64();
    let ribbon_query = query_stats(
        &keys,
        &misses,
        &adversarial_misses,
        &order,
        &phast_map,
        repeats,
        |key| {
            reopened_ribbon
                .contains(key[0])
                .then(|| phast_reopened.get(key))
        },
    )?;
    let ribbon_report = report_candidate(
        "ph-phast-pleated-ribbon8",
        rows,
        packed_bytes,
        &phast_bytes,
        &ribbon_bytes,
        &phast_map,
        mph_build_seconds + filter_keys_seconds + ribbon_build_seconds,
        slot_map_seconds,
        mph_serialization_seconds + ribbon_serialization_seconds,
        ribbon_query,
        &output.join("ph-phast-pleated-ribbon8.bin"),
        4,
    )?;

    let ptr_key_started = Instant::now();
    let ptr_keys = ptr_hash_keys(&keys)?;
    let ptr_key_build_seconds = ptr_key_started.elapsed().as_secs_f64();
    let ptr_screen = PtrHashScreenContext {
        keys: &keys,
        misses: &misses,
        adversarial_misses: &adversarial_misses,
        order: &order,
        ptr_keys: &ptr_keys,
        ptr_key_build_seconds,
        repeats,
        packed_reference_bytes: packed_bytes,
        output,
    };
    let ptr_report = report_ptr_hash_candidate(
        &ptr_screen,
        "ptr-hash-default-binaryfuse8",
        ALGORITHM_PTR_HASH,
        |hashes| PtrHashCandidate::try_new(hashes, PtrHashParams::default()),
        |function, key| function.index(key),
    )?;
    let compact_ptr_report = report_ptr_hash_candidate(
        &ptr_screen,
        "ptr-hash-compact-binaryfuse8",
        ALGORITHM_COMPACT_PTR_HASH,
        |hashes| CompactPtrHashCandidate::try_new(hashes, PtrHashParams::default_compact()),
        |function, key| function.index(key),
    )?;

    Ok(Report {
        schema: "marketworld-succinct-locator-screen-v3",
        rows,
        repeats,
        query_window_keys: QUERY_WINDOW_KEYS,
        key_model: "uniform deterministic synthetic 128-bit action-key digests; no user data",
        adversarial_query_model:
            "distinct 128-bit nonmembers constructed to collide with each member's 64-bit PtrHash digest",
        packed_v13_reference_bytes: packed_bytes,
        packed_v13_fingerprint_bits: 32,
        exact_check_model: "slot-to-sequence followed by full 128-bit source-key comparison; no SQLite evidence decode",
        ptr_hash_artifact_scope:
            "PtrHash epserde bytes are reopened only in-process from self-generated data; external loading and cross-platform persistence are not supported",
        candidates: vec![
            fmphgo_report,
            phast_report,
            binary_fuse_report,
            ribbon_report,
            ptr_report,
            compact_ptr_report,
        ],
    })
}

fn parse_args() -> Result<(Option<usize>, usize, PathBuf, Option<PathBuf>), String> {
    let mut args = env::args().skip(1);
    let mut rows = None;
    let mut repeats = DEFAULT_REPEATS;
    let mut output = PathBuf::from("runtime/succinct-locator-lab");
    let mut validate = None;
    while let Some(flag) = args.next() {
        let value = args
            .next()
            .ok_or_else(|| format!("missing value for {flag}"))?;
        match flag.as_str() {
            "--rows" => rows = Some(value.parse().map_err(|_| "invalid --rows")?),
            "--repeats" => repeats = value.parse().map_err(|_| "invalid --repeats")?,
            "--output" => output = PathBuf::from(value),
            "--validate" => validate = Some(PathBuf::from(value)),
            _ => return Err(format!("unknown argument: {flag}")),
        }
    }
    Ok((rows, repeats, output, validate))
}

fn main() -> Result<(), String> {
    let (rows, repeats, output, validate) = parse_args()?;
    if let Some(path) = validate {
        return validate_candidate_file(&path);
    }
    let rows = rows.ok_or("--rows is required")?;
    let report = run(rows, repeats, &output)?;
    let report_path = output.join("succinct-locator-screen.json");
    let json = serde_json::to_vec_pretty(&report).map_err(|error| error.to_string())?;
    fs::write(&report_path, &json).map_err(|error| format!("could not write report: {error}"))?;
    println!(
        "{}",
        String::from_utf8(json).map_err(|error| error.to_string())?
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ptr_hash_rejects_duplicate_source_digests() {
        let key = [42_u64, 99_u64];
        assert!(ptr_hash_keys(&[key, key]).is_err());
    }

    #[test]
    fn ptr_hash_adversarial_nonmember_shares_digest_but_fails_exact_identity() {
        let key = [42_u64, 99_u64];
        let miss = miss_with_same_ptr_digest(&key, 0);
        assert_ne!(miss, key);
        assert_eq!(ptr_hash_key(&miss), ptr_hash_key(&key));
        assert!(!exact_candidate(&[0, 0, 1], 0, &miss, &[key]).unwrap());
    }

    #[test]
    fn u24_round_trips_boundaries() {
        for value in [1, 127, 255, 256, 65_535, 65_536, MAX_U24] {
            let mut bytes = [0; 3];
            write_u24(&mut bytes, value).unwrap();
            assert_eq!(read_u24(&bytes).unwrap(), value);
        }
    }

    #[test]
    fn packed_reference_matches_v13_layout() {
        assert_eq!(packed_locator_bytes(1_000_000).unwrap(), 5_262_170);
    }

    #[test]
    fn framed_candidate_detects_corruption_and_bad_sequence_width() {
        let sequence_map = [0, 0, 1];
        let valid = serialize_candidate(1, 1, b"function", b"", &sequence_map).unwrap();
        assert!(parse_candidate(&valid).is_ok());
        let mut corrupt = valid.clone();
        *corrupt.last_mut().unwrap() ^= 1;
        assert!(parse_candidate(&corrupt).is_err());
        assert!(serialize_candidate(1, 1, b"function", b"", &[0, 0]).is_err());
        let mismatched = serialize_candidate(1, 1, b"function", b"x", &sequence_map).unwrap();
        assert!(parse_candidate(&mismatched).is_err());
    }

    #[test]
    fn external_ptr_hash_artifact_is_refused_before_deserialization() {
        let output = tempfile::tempdir().unwrap();
        let filter = vec![0; BinaryFuse8::DESCRIPTOR_LEN];
        for algorithm in [ALGORITHM_PTR_HASH, ALGORITHM_COMPACT_PTR_HASH] {
            let framed =
                serialize_candidate(algorithm, 1, b"untrusted", &filter, &[0, 0, 1]).unwrap();
            let path = output.path().join(format!("untrusted-{algorithm}.bin"));
            fs::write(&path, framed).unwrap();
            let error = validate_candidate_file(&path).unwrap_err();
            assert!(error.contains("external loading is disabled"));
        }
    }

    #[test]
    fn xor8_payload_rejects_fingerprint_length_mismatch() {
        let mut bytes = vec![0; 18];
        bytes[8..16].copy_from_slice(&1_u64.to_le_bytes());
        assert!(xor8_from_payload(&bytes).is_err());
    }

    #[test]
    fn exact_evidence_guard_rejects_an_absent_key_candidate() {
        let exact_key = [1_u64, 2_u64];
        let absent_key = [1_u64, 3_u64];
        let keys = [exact_key];
        let map = [0, 0, 1];
        assert!(!exact_candidate(&map, 0, &absent_key, &keys).unwrap());
        assert!(exact_candidate(&map, 0, &exact_key, &keys).unwrap());
    }

    #[test]
    fn small_cross_algorithm_screen_round_trips_exactly() {
        let output = tempfile::tempdir().unwrap();
        let report = run(1_024, 2, output.path()).unwrap();
        assert_eq!(report.candidates.len(), 6);
        assert!(report.candidates.iter().all(|candidate| {
            candidate.false_negative_count == 0
                && candidate.exact_false_accept_count == 0
                && candidate.adversarial_exact_false_accept_count == 0
                && candidate.total_locator_bytes > 0
        }));
    }
}

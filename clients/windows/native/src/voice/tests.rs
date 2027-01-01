use super::*;

#[derive(Clone, Copy)]
struct WaveFormat {
    format: u16,
    channels: u16,
    bits_per_sample: u16,
    block_align: u16,
}

fn standard_format() -> WaveFormat {
    WaveFormat {
        format: 1,
        channels: 1,
        bits_per_sample: 16,
        block_align: 2,
    }
}

fn wave_with(format: WaveFormat, sample_rate: u32, pcm: &[u8]) -> Vec<u8> {
    let mut bytes = Vec::new();
    bytes.extend_from_slice(b"RIFF");
    bytes.extend_from_slice(&0u32.to_le_bytes());
    bytes.extend_from_slice(b"WAVE");
    bytes.extend_from_slice(b"fmt ");
    bytes.extend_from_slice(&16u32.to_le_bytes());
    bytes.extend_from_slice(&format.format.to_le_bytes());
    bytes.extend_from_slice(&format.channels.to_le_bytes());
    bytes.extend_from_slice(&sample_rate.to_le_bytes());
    bytes.extend_from_slice(&(sample_rate * u32::from(format.block_align)).to_le_bytes());
    bytes.extend_from_slice(&format.block_align.to_le_bytes());
    bytes.extend_from_slice(&format.bits_per_sample.to_le_bytes());
    bytes.extend_from_slice(b"data");
    bytes.extend_from_slice(&(pcm.len() as u32).to_le_bytes());
    bytes.extend_from_slice(pcm);
    bytes
}

fn wave(sample_rate: u32, pcm: &[u8]) -> Vec<u8> {
    wave_with(standard_format(), sample_rate, pcm)
}

fn languages(values: &[&str]) -> Vec<String> {
    values.iter().map(|value| value.to_string()).collect()
}

#[test]
fn parse_wave_keeps_the_pcm_and_the_sample_rate() {
    let bytes = wave(24000, &[1, 2, 3, 4, 5, 6]);

    assert_eq!(parse_wave(&bytes), Some((24000, &[1, 2, 3, 4, 5, 6][..])));
}

#[test]
fn parse_wave_skips_padded_chunks_before_the_data_chunk() {
    let mut bytes = wave(16000, &[9, 8]);
    bytes.splice(36..36, b"LIST\x03\x00\x00\x00abc\x00".iter().copied());

    assert_eq!(parse_wave(&bytes), Some((16000, &[9, 8][..])));
}

#[test]
fn parse_wave_rejects_non_linear_pcm_formats() {
    let mut format = standard_format();
    format.format = 3;

    assert_eq!(parse_wave(&wave_with(format, 24000, &[1, 2])), None);
}

#[test]
fn parse_wave_rejects_stereo_audio() {
    let mut format = standard_format();
    format.channels = 2;

    assert_eq!(parse_wave(&wave_with(format, 24000, &[1, 2])), None);
}

#[test]
fn parse_wave_rejects_sample_depths_other_than_sixteen_bits() {
    let mut format = standard_format();
    format.bits_per_sample = 8;
    format.block_align = 1;

    assert_eq!(parse_wave(&wave_with(format, 24000, &[1, 2])), None);
}

#[test]
fn parse_wave_rejects_a_block_align_that_does_not_match_the_sample_size() {
    let mut format = standard_format();
    format.block_align = 4;

    assert_eq!(parse_wave(&wave_with(format, 24000, &[1, 2, 3, 4])), None);
}

#[test]
fn parse_wave_rejects_data_that_is_not_aligned_to_a_sample() {
    assert_eq!(parse_wave(&wave(24000, &[1, 2, 3])), None);
}

#[test]
fn parse_wave_rejects_malformed_or_truncated_headers() {
    assert_eq!(parse_wave(b""), None);
    assert_eq!(parse_wave(b"RIFF\x00\x00\x00\x00AVI "), None);

    let mut truncated = wave(24000, &[1, 2, 3, 4]);
    truncated.truncate(truncated.len() - 2);
    assert_eq!(parse_wave(&truncated), None);

    let missing_data = wave(24000, &[]);
    assert_eq!(parse_wave(&missing_data[..missing_data.len() - 8]), None);

    let zero_rate = wave(0, &[1, 2]);
    assert_eq!(parse_wave(&zero_rate), None);
}

#[test]
fn unique_languages_keep_the_first_occurrence_order_without_repeats() {
    let tags = languages(&["es-AR", "en-US", "es-AR", "", "en-GB", "en-US"]);

    assert_eq!(unique_languages(&tags), languages(&["es-AR", "en-US", "en-GB"]));
}

#[test]
fn choose_voice_index_matches_the_language_prefix_without_case() {
    let tags = languages(&["en-US", "es-AR", "es-ES"]);

    assert_eq!(choose_voice_index(&tags, Some("ES-ar")), Some(1));
    assert_eq!(choose_voice_index(&tags, Some("es")), Some(1));
    assert_eq!(choose_voice_index(&tags, Some("en")), Some(0));
}

#[test]
fn choose_voice_index_falls_back_to_the_first_installed_voice() {
    let tags = languages(&["en-US", "es-AR"]);

    assert_eq!(choose_voice_index(&tags, None), Some(0));
    assert_eq!(choose_voice_index(&tags, Some("")), Some(0));
    assert_eq!(choose_voice_index(&tags, Some("fr-FR")), Some(0));
    assert_eq!(choose_voice_index(&[], Some("es")), None);
}

#[test]
fn clamp_rate_limits_the_speaking_rate_to_the_supported_range() {
    assert_eq!(clamp_rate(None), 1.0);
    assert_eq!(clamp_rate(Some(0.1)), 0.5);
    assert_eq!(clamp_rate(Some(1.5)), 1.5);
    assert_eq!(clamp_rate(Some(20.0)), 6.0);
    assert_eq!(clamp_rate(Some(f64::NAN)), 1.0);
}

#[test]
fn voice_dispatch_rejects_unknown_operations_and_invalid_payloads() {
    assert_eq!(dispatch("halt", b"{}"), Err(UNKNOWN_OPERATION));
    assert_eq!(dispatch("voices", b"[]"), Err(crate::INVALID_PAYLOAD));
    assert_eq!(dispatch("synthesize", b"{}"), Err(crate::UNDECODABLE_PAYLOAD));
    assert_eq!(crate::dispatch("voice.halt", b"{}"), Err(UNKNOWN_OPERATION));
}

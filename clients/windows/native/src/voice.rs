use base64::Engine as _;
use serde::{Deserialize, Serialize};
use windows::Media::SpeechSynthesis::{SpeechSynthesisStream, SpeechSynthesizer, VoiceInformation};
use windows::Storage::Streams::{DataReader, IInputStream, InputStreamOptions};
use windows::core::{HSTRING, Interface};

use crate::{EmptyRequest, UNKNOWN_OPERATION, decode, encode};

const MINIMUM_SPEAKING_RATE: f64 = 0.5;
const MAXIMUM_SPEAKING_RATE: f64 = 6.0;
const DEFAULT_SPEAKING_RATE: f64 = 1.0;
const READ_CHUNK_BYTES: u32 = 64 * 1024;

#[derive(Deserialize)]
struct SynthesizeRequest {
    text: String,
    #[serde(default)]
    language: Option<String>,
    #[serde(default)]
    rate: Option<f64>,
}

#[derive(Debug, PartialEq, Serialize)]
pub(crate) struct SynthesizeAnswer {
    pcm: String,
    rate: u32,
}

pub fn dispatch(operation: &str, payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    match operation {
        "voices" => answer_voices(payload),
        "synthesize" => answer_synthesize(payload),
        _ => Err(UNKNOWN_OPERATION),
    }
}

fn answer_voices(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    decode::<EmptyRequest>(payload)?;

    encode(&voice_languages())
}

fn answer_synthesize(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: SynthesizeRequest = decode(payload)?;

    encode(&synthesize(&request))
}

fn voice_languages() -> Vec<String> {
    let languages: Vec<String> = installed_voices()
        .into_iter()
        .map(|(language, _voice)| language)
        .collect();

    unique_languages(&languages)
}

fn installed_voices() -> Vec<(String, VoiceInformation)> {
    let Ok(voices) = SpeechSynthesizer::AllVoices() else {
        return Vec::new();
    };

    voices
        .into_iter()
        .filter_map(|voice| {
            let language = voice.Language().ok()?.to_string_lossy();

            if language.is_empty() {
                return None;
            }

            Some((language, voice))
        })
        .collect()
}

fn synthesize(request: &SynthesizeRequest) -> Option<SynthesizeAnswer> {
    if request.text.trim().is_empty() {
        return None;
    }

    let voices = installed_voices();
    let languages: Vec<String> = voices
        .iter()
        .map(|(language, _voice)| language.clone())
        .collect();
    let index = choose_voice_index(&languages, request.language.as_deref())?;
    let (_language, voice) = voices.into_iter().nth(index)?;

    let synthesizer = SpeechSynthesizer::new().ok()?;
    synthesizer.SetVoice(&voice).ok()?;
    set_speaking_rate(&synthesizer, request.rate);

    let text = HSTRING::from(request.text.as_str());
    let stream = synthesizer
        .SynthesizeTextToStreamAsync(&text)
        .ok()?
        .join()
        .ok()?;
    let bytes = read_stream(&stream)?;
    let (rate, pcm) = parse_wave(&bytes)?;
    let encoded = base64::engine::general_purpose::STANDARD.encode(pcm);

    Some(SynthesizeAnswer { pcm: encoded, rate })
}

fn set_speaking_rate(synthesizer: &SpeechSynthesizer, rate: Option<f64>) {
    let Ok(options) = synthesizer.Options() else {
        return;
    };

    let _ = options.SetSpeakingRate(clamp_rate(rate));
}

fn read_stream(stream: &SpeechSynthesisStream) -> Option<Vec<u8>> {
    let input: IInputStream = stream.cast().ok()?;
    let reader = DataReader::CreateDataReader(&input).ok()?;
    reader.SetInputStreamOptions(InputStreamOptions::Partial).ok()?;
    let mut bytes = Vec::new();

    loop {
        let loaded = reader.LoadAsync(READ_CHUNK_BYTES).ok()?.join().ok()? as usize;

        if loaded == 0 {
            break;
        }

        let mut chunk = vec![0u8; loaded];
        reader.ReadBytes(&mut chunk).ok()?;
        bytes.extend_from_slice(&chunk);
    }

    Some(bytes)
}

pub(crate) fn unique_languages(languages: &[String]) -> Vec<String> {
    let mut unique: Vec<String> = Vec::new();

    for language in languages {
        if !language.is_empty() && !unique.contains(language) {
            unique.push(language.clone());
        }
    }

    unique
}

pub(crate) fn choose_voice_index(languages: &[String], wanted: Option<&str>) -> Option<usize> {
    if languages.is_empty() {
        return None;
    }

    if let Some(wanted) = wanted.map(str::trim).filter(|value| !value.is_empty()) {
        let prefix = wanted.to_lowercase();
        let matched = languages
            .iter()
            .position(|language| language.to_lowercase().starts_with(&prefix));

        if let Some(index) = matched {
            return Some(index);
        }
    }

    Some(0)
}

pub(crate) fn clamp_rate(rate: Option<f64>) -> f64 {
    match rate {
        Some(value) if value.is_finite() => {
            value.clamp(MINIMUM_SPEAKING_RATE, MAXIMUM_SPEAKING_RATE)
        }
        _ => DEFAULT_SPEAKING_RATE,
    }
}

pub(crate) fn parse_wave(bytes: &[u8]) -> Option<(u32, &[u8])> {
    if bytes.len() < 12 || &bytes[0..4] != b"RIFF" || &bytes[8..12] != b"WAVE" {
        return None;
    }

    let mut offset = 12;
    let mut sample_rate = None;
    let mut pcm = None;

    while offset + 8 <= bytes.len() {
        let id = &bytes[offset..offset + 4];
        let size = u32::from_le_bytes(bytes[offset + 4..offset + 8].try_into().ok()?) as usize;
        let start = offset + 8;
        let end = start.checked_add(size)?;

        if end > bytes.len() {
            return None;
        }

        if id == b"fmt " {
            if size < 16 {
                return None;
            }

            let found = u32::from_le_bytes(bytes[start + 4..start + 8].try_into().ok()?);

            if found == 0 {
                return None;
            }

            sample_rate = Some(found);
        } else if id == b"data" {
            pcm = Some(&bytes[start..end]);
        }

        offset = end + (size & 1);
    }

    Some((sample_rate?, pcm?))
}

#[cfg(test)]
mod tests;

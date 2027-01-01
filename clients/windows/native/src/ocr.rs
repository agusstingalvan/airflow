use base64::Engine as _;
use serde::{Deserialize, Serialize};
use windows::Graphics::Imaging::{
    BitmapAlphaMode, BitmapDecoder, BitmapPixelFormat, SoftwareBitmap,
};
use windows::Media::Ocr::OcrEngine;
use windows::Storage::Streams::{DataWriter, InMemoryRandomAccessStream};

use crate::pixels::MAXIMUM_DIMENSION;
use crate::{decode, encode};

#[derive(Deserialize)]
struct OcrRequest {
    bgra: String,
    width: u32,
    height: u32,
}

#[derive(Deserialize)]
struct EncodedRequest {
    data: String,
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub(crate) struct WordRect {
    pub(crate) x: f64,
    pub(crate) y: f64,
    pub(crate) width: f64,
    pub(crate) height: f64,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub(crate) struct LineAnswer {
    pub(crate) text: String,
    #[serde(rename = "box")]
    pub(crate) box_: [f64; 4],
}

#[derive(Serialize)]
struct OcrAnswer {
    lines: Vec<LineAnswer>,
}

pub fn answer_ocr(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: OcrRequest = decode(payload)?;
    let lines = recognize_bgra(&request.bgra, request.width, request.height);

    encode(&OcrAnswer { lines })
}

pub fn answer_ocr_encoded(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: EncodedRequest = decode(payload)?;
    let lines = decode_base64(&request.data)
        .map(|bytes| recognize_encoded(&bytes))
        .unwrap_or_default();

    encode(&OcrAnswer { lines })
}

fn recognize_bgra(encoded: &str, width: u32, height: u32) -> Vec<LineAnswer> {
    let Some(bytes) = decode_base64(encoded) else {
        return Vec::new();
    };

    if !bgra_is_valid(&bytes, width, height) {
        return Vec::new();
    }

    let Some(bitmap) = bitmap_from_bgra(&bytes, width as i32, height as i32) else {
        return Vec::new();
    };

    recognize_bitmap(&bitmap)
}

fn recognize_encoded(bytes: &[u8]) -> Vec<LineAnswer> {
    let Some(bitmap) = bitmap_from_encoded(bytes) else {
        return Vec::new();
    };

    recognize_bitmap(&bitmap)
}

fn bitmap_from_bgra(bytes: &[u8], width: i32, height: i32) -> Option<SoftwareBitmap> {
    let writer = DataWriter::new().ok()?;
    writer.WriteBytes(bytes).ok()?;
    let buffer = writer.DetachBuffer().ok()?;

    SoftwareBitmap::CreateCopyFromBuffer(&buffer, BitmapPixelFormat::Bgra8, width, height).ok()
}

fn bitmap_from_encoded(bytes: &[u8]) -> Option<SoftwareBitmap> {
    let stream = InMemoryRandomAccessStream::new().ok()?;
    let writer = DataWriter::CreateDataWriter(&stream).ok()?;
    writer.WriteBytes(bytes).ok()?;
    writer.StoreAsync().ok()?.join().ok()?;
    writer.FlushAsync().ok()?.join().ok()?;
    stream.Seek(0).ok()?;

    let decoder = BitmapDecoder::CreateAsync(&stream).ok()?.join().ok()?;
    decoder
        .GetSoftwareBitmapConvertedAsync(BitmapPixelFormat::Bgra8, BitmapAlphaMode::Premultiplied)
        .ok()?
        .join()
        .ok()
}

fn recognize_bitmap(bitmap: &SoftwareBitmap) -> Vec<LineAnswer> {
    let Ok(engine) = OcrEngine::TryCreateFromUserProfileLanguages() else {
        return Vec::new();
    };
    let Ok(operation) = engine.RecognizeAsync(bitmap) else {
        return Vec::new();
    };
    let Ok(result) = operation.join() else {
        return Vec::new();
    };
    let Ok(lines) = result.Lines() else {
        return Vec::new();
    };

    let width = bitmap.PixelWidth().unwrap_or(0) as f64;
    let height = bitmap.PixelHeight().unwrap_or(0) as f64;
    let mut answers = Vec::new();

    for line in lines {
        let Ok(text) = line.Text() else {
            continue;
        };
        let Ok(words) = line.Words() else {
            continue;
        };
        let rects: Vec<WordRect> = words
            .into_iter()
            .filter_map(|word| word.BoundingRect().ok())
            .map(|rect| WordRect {
                x: rect.X as f64,
                y: rect.Y as f64,
                width: rect.Width as f64,
                height: rect.Height as f64,
            })
            .collect();

        if let Some(answer) = line_answer(&text.to_string_lossy(), &rects, width, height) {
            answers.push(answer);
        }
    }

    answers
}

pub(crate) fn line_answer(
    text: &str,
    words: &[WordRect],
    width: f64,
    height: f64,
) -> Option<LineAnswer> {
    if text.trim().is_empty() {
        return None;
    }

    let box_ = normalize_box(words, width, height).unwrap_or([0.0; 4]);

    Some(LineAnswer {
        text: text.to_string(),
        box_,
    })
}

pub(crate) fn normalize_box(words: &[WordRect], width: f64, height: f64) -> Option<[f64; 4]> {
    if words.is_empty() || !width.is_finite() || !height.is_finite() || width <= 0.0 || height <= 0.0
    {
        return None;
    }

    if words
        .iter()
        .any(|word| !word.x.is_finite() || !word.y.is_finite() || !word.width.is_finite()
            || !word.height.is_finite())
    {
        return None;
    }

    let left = words
        .iter()
        .map(|word| word.x)
        .fold(f64::INFINITY, f64::min)
        .clamp(0.0, width);
    let top = words
        .iter()
        .map(|word| word.y)
        .fold(f64::INFINITY, f64::min)
        .clamp(0.0, height);
    let right = words
        .iter()
        .map(|word| word.x + word.width)
        .fold(f64::NEG_INFINITY, f64::max)
        .clamp(left, width);
    let bottom = words
        .iter()
        .map(|word| word.y + word.height)
        .fold(f64::NEG_INFINITY, f64::max)
        .clamp(top, height);

    Some([
        (left / width).clamp(0.0, 1.0),
        (top / height).clamp(0.0, 1.0),
        ((right - left) / width).clamp(0.0, 1.0),
        ((bottom - top) / height).clamp(0.0, 1.0),
    ])
}

pub(crate) fn decode_base64(encoded: &str) -> Option<Vec<u8>> {
    base64::engine::general_purpose::STANDARD
        .decode(encoded)
        .ok()
}

pub(crate) fn dimensions_are_valid(width: u32, height: u32) -> bool {
    width > 0 && height > 0 && width <= MAXIMUM_DIMENSION && height <= MAXIMUM_DIMENSION
}

pub(crate) fn bgra_is_valid(bytes: &[u8], width: u32, height: u32) -> bool {
    if !dimensions_are_valid(width, height) {
        return false;
    }

    let expected = width as usize * height as usize * 4;

    bytes.len() == expected
}

#[cfg(test)]
mod tests;

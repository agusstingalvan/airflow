use super::*;
use crate::{INVALID_PAYLOAD, UNDECODABLE_PAYLOAD};

fn word(x: f64, y: f64, width: f64, height: f64) -> WordRect {
    WordRect {
        x,
        y,
        width,
        height,
    }
}

#[test]
fn boxes_are_normalized_and_clamped_to_the_image() {
    let box_ = normalize_box(&[word(-10.0, 5.0, 60.0, 20.0)], 200.0, 100.0);

    assert_eq!(box_, Some([0.0, 0.05, 0.25, 0.2]));
}

#[test]
fn boxes_are_the_union_of_every_word() {
    let words = [word(10.0, 10.0, 20.0, 10.0), word(60.0, 30.0, 20.0, 15.0)];

    let box_ = normalize_box(&words, 100.0, 100.0);

    assert_eq!(box_, Some([0.1, 0.1, 0.7, 0.35]));
}

#[test]
fn boxes_reject_empty_words_invalid_size_and_non_finite_values() {
    assert_eq!(normalize_box(&[], 100.0, 100.0), None);
    assert_eq!(normalize_box(&[word(1.0, 1.0, 2.0, 2.0)], 0.0, 100.0), None);
    assert_eq!(normalize_box(&[word(f64::NAN, 1.0, 2.0, 2.0)], 100.0, 100.0), None);
}

#[test]
fn line_answer_keeps_the_text_and_skips_empty_lines() {
    let line = line_answer("Send", &[word(10.0, 20.0, 40.0, 10.0)], 100.0, 100.0);

    assert_eq!(
        line,
        Some(LineAnswer {
            text: "Send".to_string(),
            box_: [0.1, 0.2, 0.4, 0.1],
        })
    );
    assert_eq!(line_answer("   ", &[], 100.0, 100.0), None);
}

#[test]
fn base64_and_bgra_sizes_are_validated() {
    assert_eq!(decode_base64("AQID"), Some(vec![1, 2, 3]));
    assert_eq!(decode_base64("not base64!"), None);
    assert!(dimensions_are_valid(2, 2));
    assert!(!dimensions_are_valid(0, 2));
    assert!(!dimensions_are_valid(MAXIMUM_DIMENSION + 1, 2));
    assert!(bgra_is_valid(&[0u8; 16], 2, 2));
    assert!(!bgra_is_valid(&[0u8; 15], 2, 2));
}

#[test]
fn invalid_ocr_payloads_never_error_and_answer_empty_lines() {
    assert_eq!(
        crate::dispatch("pixels.ocr", b"{\"bgra\":\"not base64!\",\"width\":1,\"height\":1}"),
        Ok(b"{\"lines\":[]}".to_vec())
    );
    assert_eq!(
        crate::dispatch("pixels.ocr_encoded", b"{\"data\":\"AQID\"}"),
        Ok(b"{\"lines\":[]}".to_vec())
    );
}

#[test]
fn unknown_ocr_operation_is_rejected() {
    assert_eq!(
        crate::dispatch("pixels.ocr_scan", b"{}"),
        Err(crate::UNKNOWN_OPERATION)
    );
}

#[test]
fn non_object_ocr_payload_is_rejected() {
    assert_eq!(
        crate::dispatch("pixels.ocr", b"[]"),
        Err(INVALID_PAYLOAD)
    );
    assert_eq!(
        crate::dispatch("pixels.ocr_encoded", b"{}"),
        Err(UNDECODABLE_PAYLOAD)
    );
}

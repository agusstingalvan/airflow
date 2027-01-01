use windows::Win32::Foundation::RECT;

use super::*;
use crate::capture::dimensions_are_valid;
use crate::{INVALID_PAYLOAD, UNDECODABLE_PAYLOAD};

#[test]
fn unknown_pixels_operation_is_rejected() {
    assert_eq!(
        crate::dispatch("pixels.halt", b"{}"),
        Err(UNKNOWN_OPERATION)
    );
}

#[test]
fn non_object_pixels_payload_is_rejected() {
    assert_eq!(
        crate::dispatch("pixels.grab", b"[]"),
        Err(INVALID_PAYLOAD)
    );
}

#[test]
fn malformed_pixels_payload_is_rejected() {
    assert_eq!(
        crate::dispatch("pixels.window", b"{\"pid\":\"one\"}"),
        Err(UNDECODABLE_PAYLOAD)
    );
    assert_eq!(
        crate::dispatch("pixels.grab", b"{}"),
        Err(UNDECODABLE_PAYLOAD)
    );
}

#[test]
fn rect_to_frame_subtracts_the_origin() {
    let frame = rect_to_frame(RECT {
        left: -100,
        top: 40,
        right: 300,
        bottom: 340,
    });

    assert_eq!(frame, [-100, 40, 400, 300]);
}

#[test]
fn dimensions_reject_empty_and_oversized_windows() {
    assert!(dimensions_are_valid(1, 1));
    assert!(dimensions_are_valid(MAXIMUM_DIMENSION as i32, 10));
    assert!(!dimensions_are_valid(0, 10));
    assert!(!dimensions_are_valid(10, -1));
    assert!(!dimensions_are_valid(MAXIMUM_DIMENSION as i32 + 1, 10));
}

#[test]
fn invalid_window_numbers_are_rejected_without_native_calls() {
    assert_eq!(
        crate::dispatch("pixels.grab", b"{\"window\":0}"),
        Ok(b"null".to_vec())
    );
    assert_eq!(
        crate::dispatch("pixels.grab", b"{\"window\":-5}"),
        Ok(b"null".to_vec())
    );
}

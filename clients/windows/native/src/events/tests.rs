use super::*;
use crate::{INVALID_PAYLOAD, UNDECODABLE_PAYLOAD};

#[test]
fn unknown_operation_is_rejected() {
    assert_eq!(crate::dispatch("events.halt", b"{}"), Err(UNKNOWN_OPERATION));
}

#[test]
fn non_object_payload_is_rejected() {
    assert_eq!(crate::dispatch("events.key", b"[]"), Err(INVALID_PAYLOAD));
}

#[test]
fn malformed_payloads_are_rejected() {
    assert_eq!(
        crate::dispatch("events.key", b"{\"pid\":\"one\",\"vk\":65,\"down\":true}"),
        Err(UNDECODABLE_PAYLOAD)
    );
    assert_eq!(
        crate::dispatch("events.click", b"{\"pid\":1}"),
        Err(UNDECODABLE_PAYLOAD)
    );
}

#[test]
fn system_keys_are_rejected() {
    for vk in [VK_LWIN.0, VK_RWIN.0, VK_APPS.0, VK_TAB.0] {
        assert!(is_system_key(vk), "vk {vk:#x} should be rejected");
    }

    for vk in [0x41, 0x11, 0x12, 0x10] {
        assert!(!is_system_key(vk), "vk {vk:#x} should be allowed");
    }
}

#[test]
fn system_key_dispatch_is_false() {
    assert_eq!(
        crate::dispatch("events.key", b"{\"pid\":1,\"vk\":91,\"down\":true}"),
        Ok(b"false".to_vec())
    );
    assert_eq!(
        crate::dispatch("events.key", b"{\"pid\":1,\"vk\":9,\"down\":true}"),
        Ok(b"false".to_vec())
    );
}

#[test]
fn key_lparam_carries_scan_code_and_direction_bits() {
    let down = key_lparam(0x1E, false, true);
    let up = key_lparam(0x1E, false, false);
    let extended = key_lparam(0x1E, true, true);

    assert_eq!(down.0 as u32, 0x001E_0001);
    assert_eq!(up.0 as u32, 0xC01E_0001);
    assert_eq!(extended.0 as u32, 0x011E_0001);
    assert_eq!(key_message(true), WM_KEYDOWN);
    assert_eq!(key_message(false), WM_KEYUP);
}

#[test]
fn lparam_packs_signed_coordinates_in_two_words() {
    let lparam = make_lparam(10, 20);
    let negative = make_lparam(-1, -2);

    assert_eq!(lparam.0 as u32, 0x0014_000A);
    assert_eq!(negative.0 as u32, 0xFFFE_FFFF);
}

#[test]
fn client_lparam_uses_the_converted_point() {
    let point = POINT { x: 12, y: -3 };
    let lparam = client_lparam(point);

    assert_eq!(lparam.0 as u32, 0xFFFD_000C);
}

#[test]
fn wheel_wparam_puts_the_amount_in_the_high_word() {
    assert_eq!(wheel_wparam(120).0, 0x0078_0000);
    assert_eq!(wheel_wparam(-120).0, 0xFF88_0000);
    assert_eq!(wheel_wparam(120).0 & 0xFFFF, 0);
}

#[test]
fn rect_center_is_the_middle_of_the_frame() {
    let center = rect_center(RECT {
        left: 100,
        top: 50,
        right: 300,
        bottom: 250,
    });

    assert_eq!(center.x, 200);
    assert_eq!(center.y, 150);
}

#[test]
fn unknown_button_is_rejected() {
    assert!(button_configuration("left").is_some());
    assert!(button_configuration("right").is_some());
    assert!(button_configuration("middle").is_none());
    assert!(button_configuration("thumb").is_none());
}

#[test]
fn left_and_right_buttons_use_their_messages_and_wparam() {
    let left = button_configuration("left").expect("left is known");
    let right = button_configuration("right").expect("right is known");

    assert_eq!(left.down_message, WM_LBUTTONDOWN);
    assert_eq!(left.up_message, WM_LBUTTONUP);
    assert_eq!(left.down_wparam, MK_LBUTTON);
    assert_eq!(right.down_message, WM_RBUTTONDOWN);
    assert_eq!(right.up_message, WM_RBUTTONUP);
    assert_eq!(right.down_wparam, MK_RBUTTON);
}

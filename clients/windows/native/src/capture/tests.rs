use windows::Win32::Foundation::RECT;

use super::*;

fn rect(left: i32, top: i32, right: i32, bottom: i32) -> RECT {
    RECT {
        left,
        top,
        right,
        bottom,
    }
}

#[test]
fn capture_region_crops_the_invisible_border_to_the_dwm_frame() {
    let region = capture_region(rect(100, 100, 500, 400), rect(108, 100, 492, 392)).unwrap();

    assert_eq!(region.window_width, 400);
    assert_eq!(region.window_height, 300);
    assert_eq!(region.offset_x, 8);
    assert_eq!(region.offset_y, 0);
    assert_eq!(region.width, 384);
    assert_eq!(region.height, 292);
}

#[test]
fn crop_region_keeps_only_the_visible_rows_and_columns() {
    let source: Vec<u8> = (0..36u8).collect();
    let region = capture_region(rect(0, 0, 3, 3), rect(1, 1, 3, 3)).unwrap();

    let cropped = crop_region(&source, region);

    let expected: Vec<u8> = (16..24).chain(28..36).collect();
    assert_eq!(cropped, expected);
}

#[test]
fn capture_region_rejects_frames_outside_the_window() {
    assert!(capture_region(rect(0, 0, 10, 10), rect(-1, 0, 9, 10)).is_none());
    assert!(capture_region(rect(0, 0, 10, 10), rect(0, 0, 11, 10)).is_none());
    assert!(capture_region(rect(0, 0, 10, 10), rect(0, 0, 10, 11)).is_none());
}

#[test]
fn capture_region_rejects_empty_frames_and_windows() {
    assert!(capture_region(rect(0, 0, 10, 10), rect(2, 2, 2, 10)).is_none());
    assert!(capture_region(rect(0, 0, 10, 10), rect(2, 2, 10, 2)).is_none());
    assert!(capture_region(rect(0, 0, 0, 10), rect(0, 0, 0, 10)).is_none());
}

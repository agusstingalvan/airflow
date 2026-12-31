pub fn ax_role(control_type: i32) -> &'static str {
    match control_type {
        50000 => "AXButton",
        50001 => "AXGrid",
        50002 => "AXCheckBox",
        50003 => "AXPopUpButton",
        50004 => "AXTextField",
        50005 => "AXLink",
        50006 => "AXImage",
        50007 => "AXRow",
        50008 => "AXList",
        50009 => "AXMenu",
        50010 => "AXMenuBar",
        50011 => "AXMenuItem",
        50012 => "AXProgressIndicator",
        50013 => "AXRadioButton",
        50014 => "AXScrollBar",
        50015 => "AXSlider",
        50016 => "AXIncrementor",
        50017 => "AXGroup",
        50018 => "AXTabGroup",
        50019 => "AXRadioButton",
        50020 => "AXStaticText",
        50021 => "AXToolbar",
        50022 => "AXHelpTag",
        50023 => "AXOutline",
        50024 => "AXRow",
        50025 => "AXGroup",
        50026 => "AXGroup",
        50027 => "AXValueIndicator",
        50028 => "AXTable",
        50029 => "AXRow",
        50030 => "AXWebArea",
        50031 => "AXButton",
        50032 => "AXWindow",
        50033 => "AXGroup",
        50034 => "AXGroup",
        50035 => "AXColumn",
        50036 => "AXTable",
        50037 => "AXGroup",
        50038 => "AXSplitter",
        50039 => "AXGroup",
        50040 => "AXToolbar",
        _ => "AXGroup",
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn edges_map_to_ax_roles() {
        assert_eq!(ax_role(50000), "AXButton");
        assert_eq!(ax_role(50004), "AXTextField");
        assert_eq!(ax_role(50011), "AXMenuItem");
        assert_eq!(ax_role(50020), "AXStaticText");
        assert_eq!(ax_role(50030), "AXWebArea");
        assert_eq!(ax_role(50032), "AXWindow");
        assert_eq!(ax_role(50040), "AXToolbar");
    }

    #[test]
    fn middle_control_types_map_to_ax_roles() {
        assert_eq!(ax_role(50002), "AXCheckBox");
        assert_eq!(ax_role(50005), "AXLink");
        assert_eq!(ax_role(50008), "AXList");
        assert_eq!(ax_role(50013), "AXRadioButton");
        assert_eq!(ax_role(50023), "AXOutline");
        assert_eq!(ax_role(50028), "AXTable");
        assert_eq!(ax_role(50038), "AXSplitter");
    }

    #[test]
    fn unknown_control_types_fall_back_to_group() {
        assert_eq!(ax_role(0), "AXGroup");
        assert_eq!(ax_role(59999), "AXGroup");
    }
}

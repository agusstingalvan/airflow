use std::collections::HashMap;

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::{decode, encode, EmptyRequest, UNKNOWN_OPERATION};

#[derive(Deserialize)]
struct AppElementRequest {
    pid: u32,
}

#[derive(Deserialize)]
struct AttrsRequest {
    handle: u64,
    names: Vec<String>,
}

#[derive(Deserialize)]
struct AttrRawRequest {
    handle: u64,
    name: String,
}

#[derive(Deserialize)]
struct SetAttrRequest {
    handle: u64,
    name: String,
    value: Value,
}

#[derive(Deserialize)]
struct PerformRequest {
    handle: u64,
    action: String,
}

#[derive(Deserialize)]
struct HandleRequest {
    handle: u64,
}

#[derive(Deserialize)]
struct ElementAtRequest {
    handle: u64,
    x: i32,
    y: i32,
}

#[derive(Serialize)]
struct FrontAnswer {
    pid: u32,
    name: String,
    bundle_id: String,
    path: String,
}

pub fn dispatch(operation: &str, payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    match operation {
        "front" => answer_front(payload),
        "app_element" => answer_app_element(payload),
        "attrs" => answer_attrs(payload),
        "attr_raw" => answer_attr_raw(payload),
        "set_attr" => answer_set_attr(payload),
        "perform" => answer_perform(payload),
        "actions" => answer_actions(payload),
        "pid_of" => answer_pid_of(payload),
        "element_at" => answer_element_at(payload),
        _ => Err(UNKNOWN_OPERATION),
    }
}

fn answer_front(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    decode::<EmptyRequest>(payload)?;

    let answer = crate::uia::foreground_pid().map(|pid| {
        let path = crate::uia::process_image_path(pid);
        let name = crate::uia::executable_stem(&path);
        let bundle_id = crate::uia::executable_file_name(&path).to_lowercase();

        FrontAnswer {
            pid,
            name,
            bundle_id,
            path,
        }
    });

    encode(&answer)
}

fn answer_app_element(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: AppElementRequest = decode(payload)?;

    encode(&crate::uia::intern_app(request.pid))
}

fn answer_attrs(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: AttrsRequest = decode(payload)?;
    let answer = if request.handle == 0 || crate::uia::has_entry(request.handle) {
        crate::uia::with_automation(|automation| {
            crate::uia::attrs(automation, request.handle, &request.names)
        })
        .unwrap_or_else(|| null_attrs(&request.names))
    } else {
        null_attrs(&request.names)
    };

    encode(&answer)
}

fn answer_attr_raw(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: AttrRawRequest = decode(payload)?;
    let answer = if request.handle == 0 || crate::uia::has_entry(request.handle) {
        crate::uia::with_automation(|automation| {
            crate::uia::attr_raw(automation, request.handle, &request.name)
        })
        .unwrap_or(Value::Null)
    } else {
        Value::Null
    };

    encode(&answer)
}

fn answer_set_attr(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: SetAttrRequest = decode(payload)?;
    let answer = if crate::uia::has_entry(request.handle) {
        crate::uia::with_automation(|_automation| {
            crate::uia::set_attr(request.handle, &request.name, &request.value)
        })
        .unwrap_or(1)
    } else {
        1
    };

    encode(&answer)
}

fn answer_perform(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: PerformRequest = decode(payload)?;
    let answer = if crate::uia::has_entry(request.handle) {
        crate::uia::with_automation(|_automation| {
            crate::uia::perform(request.handle, &request.action)
        })
        .unwrap_or(1)
    } else {
        1
    };

    encode(&answer)
}

fn answer_actions(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: HandleRequest = decode(payload)?;
    let answer = if crate::uia::has_entry(request.handle) {
        crate::uia::with_automation(|_automation| crate::uia::actions(request.handle))
            .unwrap_or_default()
    } else {
        Vec::new()
    };

    encode(&answer)
}

fn answer_pid_of(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: HandleRequest = decode(payload)?;
    let answer = crate::uia::pid_of(request.handle);

    encode(&answer)
}

fn answer_element_at(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: ElementAtRequest = decode(payload)?;
    let answer = if crate::uia::has_entry(request.handle) {
        crate::uia::with_automation(|automation| {
            crate::uia::element_at(automation, request.handle, request.x, request.y)
        })
        .flatten()
    } else {
        None
    };

    encode(&answer)
}

fn null_attrs(names: &[String]) -> HashMap<String, Value> {
    names
        .iter()
        .map(|name| (name.clone(), Value::Null))
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{INVALID_PAYLOAD, UNDECODABLE_PAYLOAD};

    #[test]
    fn unknown_operation_is_rejected() {
        assert_eq!(crate::dispatch("screen.halt", b"{}"), Err(UNKNOWN_OPERATION));
    }

    #[test]
    fn non_object_payload_is_rejected() {
        assert_eq!(
            crate::dispatch("screen.attrs", b"[]"),
            Err(INVALID_PAYLOAD)
        );
    }

    #[test]
    fn malformed_attrs_payload_is_rejected() {
        assert_eq!(
            crate::dispatch("screen.attrs", b"{\"handle\":\"one\",\"names\":[]}"),
            Err(UNDECODABLE_PAYLOAD)
        );
    }

    #[test]
    fn pid_of_an_unknown_handle_is_null() {
        assert_eq!(
            crate::dispatch("screen.pid_of", b"{\"handle\":999999}"),
            Ok(b"null".to_vec())
        );
    }
}

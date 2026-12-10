//! Conversions between [`Node`] and serde: serialize a tree, build one from
//! any `Serialize` value, deserialize a tree into a typed value.

use serde::de::DeserializeOwned;
use serde::ser::{SerializeMap, SerializeSeq};
use serde::{Serialize, Serializer};

use crate::error::{Error, Result};
use crate::node::{Mapping, Node, Value};

/// Serializes the plain data. Tags are dropped; non-string mapping keys are
/// passed to the serializer as they are (JSON-like formats reject them).
impl Serialize for Node {
    fn serialize<S: Serializer>(&self, s: S) -> Result<S::Ok, S::Error> {
        match &self.value {
            Value::Null => s.serialize_unit(),
            Value::Bool(b) => s.serialize_bool(*b),
            Value::Int(i) => s.serialize_i64(*i),
            Value::Float(f) => s.serialize_f64(*f),
            Value::Str(v) => s.serialize_str(v),
            Value::Seq(items) => {
                let mut seq = s.serialize_seq(Some(items.len()))?;
                for item in items {
                    seq.serialize_element(item)?;
                }
                seq.end()
            }
            Value::Map(m) => {
                let mut map = s.serialize_map(Some(m.len()))?;
                for (k, v) in m.iter() {
                    map.serialize_entry(k, v)?;
                }
                map.end()
            }
        }
    }
}

impl From<serde_json::Value> for Node {
    fn from(v: serde_json::Value) -> Self {
        use serde_json::Value as J;
        Node::new(match v {
            J::Null => Value::Null,
            J::Bool(b) => Value::Bool(b),
            J::Number(n) => match n.as_i64() {
                Some(i) => Value::Int(i),
                None => Value::Float(n.as_f64().unwrap_or(f64::NAN)),
            },
            J::String(s) => Value::Str(s),
            J::Array(items) => Value::Seq(items.into_iter().map(Node::from).collect()),
            J::Object(obj) => Value::Map(
                obj.into_iter().map(|(k, v)| (Node::str(k), Node::from(v))).collect::<Mapping>(),
            ),
        })
    }
}

impl Node {
    /// Build a tree from any serializable value.
    pub fn from_serialize<T: Serialize + ?Sized>(value: &T) -> Result<Node> {
        serde_json::to_value(value).map(Node::from).map_err(|e| Error::Dump(e.to_string()))
    }

    /// Deserialize the plain data into `T`. Non-string keys become strings.
    pub fn deserialize<T: DeserializeOwned>(&self) -> Result<T> {
        serde_json::from_value(self.to_json()).map_err(|e| Error::Syntax {
            message: e.to_string(),
            span: self.span.clone(),
            snippet: None,
        })
    }

    /// The plain data as a JSON value. Non-string keys are stringified, NaN
    /// and infinities become `null`.
    pub fn to_json(&self) -> serde_json::Value {
        use serde_json::Value as J;
        match &self.value {
            Value::Null => J::Null,
            Value::Bool(b) => J::Bool(*b),
            Value::Int(i) => J::from(*i),
            Value::Float(f) => serde_json::Number::from_f64(*f).map_or(J::Null, J::Number),
            Value::Str(s) => J::String(s.clone()),
            Value::Seq(items) => J::Array(items.iter().map(Node::to_json).collect()),
            Value::Map(m) => {
                J::Object(m.iter().map(|(k, v)| (key_string(k), v.to_json())).collect())
            }
        }
    }
}

/// A mapping key as a string: strings as-is, scalars in their plain form,
/// collections as compact JSON.
pub fn key_string(k: &Node) -> String {
    match &k.value {
        Value::Str(s) => s.clone(),
        Value::Null => "null".into(),
        Value::Bool(b) => b.to_string(),
        Value::Int(i) => i.to_string(),
        Value::Float(f) => f.to_string(),
        _ => k.to_json().to_string(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn json_roundtrip() {
        let v = serde_json::json!({"a": [1, 2.5, "x", null, true], "b": {"c": {}}});
        let node = Node::from(v.clone());
        assert_eq!(node.to_json(), v);
        assert_eq!(serde_json::to_value(&node).unwrap(), v);
        #[derive(serde::Deserialize, PartialEq, Debug)]
        struct B {
            c: std::collections::BTreeMap<String, i32>,
        }
        let b: B = node.as_map().unwrap().get_str("b").unwrap().deserialize().unwrap();
        assert!(b.c.is_empty());
    }
}

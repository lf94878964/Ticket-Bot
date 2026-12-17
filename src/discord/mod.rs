//! 直接使用 Discord REST/Gateway JSON：modal 的上傳、下拉、勾選元件
//! 在現有 Rust 框架支援不完整，自己組 JSON 最穩定。
pub mod components;
pub mod gateway;
pub mod interaction;
pub mod rest;

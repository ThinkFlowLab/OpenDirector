# DeepSeek offline tokenizer data

The compressed JSON data comes from the offline tokenizer linked by the official
DeepSeek API token-usage documentation, retrieved on 2026-11-23:

- Documentation: https://api-docs.deepseek.com/quick_start/token_usage/
- Download: https://cdn.deepseek.com/api-docs/deepseek_v4_tokenizer.zip
- Archive entry: `deepseek_v4_tokenizer/tokenizer.json`
- Uncompressed SHA-256: `89085f12ef79460ac5f66d1119325ddfc694b4ab209d80bbd81d35f081dc9614`

Only the tokenizer JSON is included, deterministically gzip-compressed. The
downloaded Python demo is not included or executed. Runtime loading uses the
local `tokenizers.Tokenizer` data parser without remote code or network access.
Chat/tool framing is estimated separately; provider usage is authoritative.

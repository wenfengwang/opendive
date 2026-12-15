// Recorded from the Magpie gateway (codex/gpt-6.3-astra) on December 15, 2026.
// User identifiers and cache keys are redacted; everything else is verbatim.

enum GatewayFixtures {
    /// A step reply streamed over HTTP: `open "Notes"` then one spoken line.
    static let text = #"""
event: response.created
data: {"type":"response.created","sequence_number":0,"response":{"input_transformations":[],"id":"resp_008d51e09e152970016b21125dc0a487d1afce009b5f874a6b","object":"response","created_at":1797329501,"completed_at":null,"status":"in_progress","background":false,"frequency_penalty":0.0,"presence_penalty":0.0,"moderation":null,"model":"codex/gpt-6.3-astra","access_programs":{"cyber":"standard"},"previous_response_id":null,"instructions":null,"output":[],"error":null,"incomplete_details":null,"tools":[],"tool_choice":"auto","parallel_tool_calls":true,"prompt_cache_key":"redacted","prompt_cache_retention":"24h","text":{"format":{"type":"text"},"verbosity":"medium"},"top_p":1.0,"top_logprobs":0,"temperature":1.0,"reasoning":{"effort":"low","summary":"detailed","context":"all_turns","mode":"standard"},"user":null,"usage":null,"tool_usage":{"image_gen":{"input_tokens":0,"output_tokens":0,"total_tokens":0,"input_tokens_details":{"text_tokens":0,"image_tokens":0},"output_tokens_details":{"image_tokens":0,"text_tokens":0}},"web_search":{"num_requests":0}},"safety_identifier":"user-redacted","store":false,"metadata":{},"max_output_tokens":null,"max_tool_calls":null,"service_tier":"auto","truncation":"disabled","image":{"context_compression":"enabled"}},"safety_buffering":false}

event: response.in_progress
data: {"type":"response.in_progress","sequence_number":1,"response":{"input_transformations":[],"id":"resp_008d51e09e152970016b21125dc0a487d1afce009b5f874a6b","object":"response","created_at":1797329501,"completed_at":null,"status":"in_progress","background":false,"frequency_penalty":0.0,"presence_penalty":0.0,"moderation":null,"model":"codex/gpt-6.3-astra","access_programs":{"cyber":"standard"},"previous_response_id":null,"instructions":null,"output":[],"error":null,"incomplete_details":null,"tools":[],"tool_choice":"auto","parallel_tool_calls":true,"prompt_cache_key":"redacted","prompt_cache_retention":"24h","text":{"format":{"type":"text"},"verbosity":"medium"},"top_p":1.0,"top_logprobs":0,"temperature":1.0,"reasoning":{"effort":"low","summary":"detailed","context":"all_turns","mode":"standard"},"user":null,"usage":null,"tool_usage":{"image_gen":{"input_tokens":0,"output_tokens":0,"total_tokens":0,"input_tokens_details":{"text_tokens":0,"image_tokens":0},"output_tokens_details":{"image_tokens":0,"text_tokens":0}},"web_search":{"num_requests":0}},"safety_identifier":"user-redacted","store":false,"metadata":{},"max_output_tokens":null,"max_tool_calls":null,"service_tier":"auto","truncation":"disabled","image":{"context_compression":"enabled"}},"safety_buffering":false}

event: response.output_item.added
data: {"type":"response.output_item.added","sequence_number":2,"output_index":0,"item":{"type":"message","id":"msg_008d51e09e152970016b21125e851487d193e960759fffdd1f","role":"assistant","status":"in_progress","content":[],"phase":"final_answer"}}

event: response.content_part.added
data: {"type":"response.content_part.added","sequence_number":3,"item_id":"msg_008d51e09e152970016b21125e851487d193e960759fffdd1f","output_index":0,"content_index":0,"part":{"type":"output_text","text":"","annotations":[],"logprobs":[]}}

event: response.output_text.delta
data: {"type":"response.output_text.delta","sequence_number":4,"item_id":"msg_008d51e09e152970016b21125e851487d193e960759fffdd1f","output_index":0,"content_index":0,"delta":"open","logprobs":[],"safety_buffering":false,"obfuscation":"V3YcsZ2xgpox"}

event: response.output_text.delta
data: {"type":"response.output_text.delta","sequence_number":5,"item_id":"msg_008d51e09e152970016b21125e851487d193e960759fffdd1f","output_index":0,"content_index":0,"delta":" \"","logprobs":[],"safety_buffering":false,"obfuscation":"skpluSR8lNy0JN"}

event: response.output_text.delta
data: {"type":"response.output_text.delta","sequence_number":6,"item_id":"msg_008d51e09e152970016b21125e851487d193e960759fffdd1f","output_index":0,"content_index":0,"delta":"Notes","logprobs":[],"safety_buffering":false,"obfuscation":"gWvcQzvaobg"}

event: response.output_text.delta
data: {"type":"response.output_text.delta","sequence_number":7,"item_id":"msg_008d51e09e152970016b21125e851487d193e960759fffdd1f","output_index":0,"content_index":0,"delta":"\"\n","logprobs":[],"safety_buffering":false,"obfuscation":"6XLiVn2K6w6Pb9"}

event: response.output_text.delta
data: {"type":"response.output_text.delta","sequence_number":8,"item_id":"msg_008d51e09e152970016b21125e851487d193e960759fffdd1f","output_index":0,"content_index":0,"delta":"I","logprobs":[],"safety_buffering":false,"obfuscation":"oNzrpU420BmACuN"}

event: response.output_text.delta
data: {"type":"response.output_text.delta","sequence_number":9,"item_id":"msg_008d51e09e152970016b21125e851487d193e960759fffdd1f","output_index":0,"content_index":0,"delta":" can","logprobs":[],"safety_buffering":false,"obfuscation":"N5bCGn5SKZmz"}

event: response.output_text.delta
data: {"type":"response.output_text.delta","sequence_number":10,"item_id":"msg_008d51e09e152970016b21125e851487d193e960759fffdd1f","output_index":0,"content_index":0,"delta":"’t","logprobs":[],"safety_buffering":false,"obfuscation":"X8BJJXilrk6SNC"}

event: response.output_text.delta
data: {"type":"response.output_text.delta","sequence_number":11,"item_id":"msg_008d51e09e152970016b21125e851487d193e960759fffdd1f","output_index":0,"content_index":0,"delta":" open","logprobs":[],"safety_buffering":false,"obfuscation":"Zql6kx3YcdT"}

event: response.output_text.delta
data: {"type":"response.output_text.delta","sequence_number":12,"item_id":"msg_008d51e09e152970016b21125e851487d193e960759fffdd1f","output_index":0,"content_index":0,"delta":" Notes","logprobs":[],"safety_buffering":false,"obfuscation":"wiD6VxK7h8"}

event: response.output_text.delta
data: {"type":"response.output_text.delta","sequence_number":13,"item_id":"msg_008d51e09e152970016b21125e851487d193e960759fffdd1f","output_index":0,"content_index":0,"delta":" directly","logprobs":[],"safety_buffering":false,"obfuscation":"wWlGjXc"}

event: response.output_text.delta
data: {"type":"response.output_text.delta","sequence_number":14,"item_id":"msg_008d51e09e152970016b21125e851487d193e960759fffdd1f","output_index":0,"content_index":0,"delta":" from","logprobs":[],"safety_buffering":false,"obfuscation":"SFa3LYn8nwC"}

event: response.output_text.delta
data: {"type":"response.output_text.delta","sequence_number":15,"item_id":"msg_008d51e09e152970016b21125e851487d193e960759fffdd1f","output_index":0,"content_index":0,"delta":" here","logprobs":[],"safety_buffering":false,"obfuscation":"rvcKVNbdkeD"}

event: response.output_text.delta
data: {"type":"response.output_text.delta","sequence_number":16,"item_id":"msg_008d51e09e152970016b21125e851487d193e960759fffdd1f","output_index":0,"content_index":0,"delta":".","logprobs":[],"safety_buffering":false,"obfuscation":"0hJIv1EfNY36jUN"}

event: response.output_text.done
data: {"type":"response.output_text.done","sequence_number":18,"item_id":"msg_008d51e09e152970016b21125e851487d193e960759fffdd1f","output_index":0,"content_index":0,"text":"open \"Notes\"\nI can’t open Notes directly from here.","logprobs":[]}

event: response.content_part.done
data: {"type":"response.content_part.done","sequence_number":19,"item_id":"msg_008d51e09e152970016b21125e851487d193e960759fffdd1f","output_index":0,"content_index":0,"part":{"type":"output_text","text":"open \"Notes\"\nI can’t open Notes directly from here.","annotations":[],"logprobs":[]}}

event: response.output_item.done
data: {"type":"response.output_item.done","sequence_number":20,"output_index":0,"item":{"type":"message","id":"msg_008d51e09e152970016b21125e851487d193e960759fffdd1f","role":"assistant","status":"completed","content":[{"type":"output_text","text":"open \"Notes\"\nI can’t open Notes directly from here.","annotations":[],"logprobs":[]}],"phase":"final_answer"}}

event: response.completed
data: {"type":"response.completed","sequence_number":21,"response":{"input_transformations":[],"id":"resp_008d51e09e152970016b21125dc0a487d1afce009b5f874a6b","object":"response","created_at":1797329501,"completed_at":1797329502,"status":"completed","background":false,"frequency_penalty":0.0,"presence_penalty":0.0,"moderation":null,"model":"codex/gpt-6.3-astra","access_programs":{"cyber":"standard"},"previous_response_id":null,"instructions":null,"output":[{"type":"message","id":"msg_008d51e09e152970016b21125e851487d193e960759fffdd1f","role":"assistant","status":"completed","content":[{"type":"output_text","text":"open \"Notes\"\nI can’t open Notes directly from here.","annotations":[],"logprobs":[]}],"phase":"final_answer"}],"error":null,"incomplete_details":null,"tools":[],"tool_choice":"auto","parallel_tool_calls":true,"prompt_cache_key":"redacted","prompt_cache_retention":"24h","text":{"format":{"type":"text"},"verbosity":"medium"},"top_p":1.0,"top_logprobs":0,"temperature":1.0,"reasoning":{"effort":"low","summary":"detailed","context":"all_turns","mode":"standard"},"user":null,"usage":{"input_tokens":3507,"input_tokens_details":{"cached_tokens":3456,"cache_write_tokens":0,"cache_write_tokens_details":{"ttl_30m_tokens":0,"ttl_12h_tokens":0}},"output_tokens":17,"output_tokens_details":{"reasoning_tokens":0},"total_tokens":3524,"attribution":{"items":{"msg_008d51e09e152970016b21125dc0d887d187e9dcc7e01af960":{"input_tokens":8,"cached_tokens":0,"cache_write_tokens":0,"output_tokens":0,"content":[{"input_tokens":8,"cached_tokens":0,"cache_write_tokens":0,"output_tokens":0}]},"msg_008d51e09e152970016b21125dc0d887d1b3bbf0fa336f089d":{"input_tokens":22,"cached_tokens":0,"cache_write_tokens":0,"output_tokens":0,"content":[{"input_tokens":22,"cached_tokens":0,"cache_write_tokens":0,"output_tokens":0}]},"msg_008d51e09e152970016b21125dc0d887d1be65903efe7ad18c":{"input_tokens":3475,"cached_tokens":3456,"cache_write_tokens":0,"output_tokens":0,"content":[{"input_tokens":3475,"cached_tokens":3456,"cache_write_tokens":0,"output_tokens":0}]},"msg_008d51e09e152970016b21125e851487d193e960759fffdd1f":{"input_tokens":2,"cached_tokens":0,"cache_write_tokens":0,"output_tokens":17,"content":[{"input_tokens":2,"cached_tokens":0,"cache_write_tokens":0,"output_tokens":17}]}}}},"tool_usage":{"image_gen":{"input_tokens":0,"output_tokens":0,"total_tokens":0,"input_tokens_details":{"text_tokens":0,"image_tokens":0},"output_tokens_details":{"image_tokens":0,"text_tokens":0}},"web_search":{"num_requests":0}},"safety_identifier":"user-redacted","store":false,"metadata":{},"max_output_tokens":null,"max_tool_calls":null,"service_tier":"default","truncation":"disabled","image":{"context_compression":"enabled"}},"safety_buffering":false}
"""#

    /// A forced `open_app` function call.
    static let functionCall = #"""
event: response.created
data: {"type":"response.created","sequence_number":0,"response":{"input_transformations":[],"id":"resp_04251f2bd4cbff81016b21125ede0487d1ade0867fea6608c0","object":"response","created_at":1797329503,"completed_at":null,"status":"in_progress","background":false,"frequency_penalty":0.0,"presence_penalty":0.0,"moderation":null,"model":"codex/gpt-6.3-astra","access_programs":{"cyber":"standard"},"previous_response_id":null,"instructions":null,"output":[],"error":null,"incomplete_details":null,"tools":[{"type":"function","name":"open_app","description":"Open an app","parameters":{"additionalProperties":false,"properties":{"name":{"type":"string"}},"required":["name"],"type":"object"},"output_schema":null,"strict":true}],"tool_choice":"required","parallel_tool_calls":true,"prompt_cache_key":"redacted","prompt_cache_retention":"24h","text":{"format":{"type":"text"},"verbosity":"medium"},"top_p":1.0,"top_logprobs":0,"temperature":1.0,"reasoning":{"effort":"low","summary":"detailed","context":"all_turns","mode":"standard"},"user":null,"usage":null,"tool_usage":{"image_gen":{"input_tokens":0,"output_tokens":0,"total_tokens":0,"input_tokens_details":{"text_tokens":0,"image_tokens":0},"output_tokens_details":{"image_tokens":0,"text_tokens":0}},"web_search":{"num_requests":0}},"safety_identifier":"user-redacted","store":false,"metadata":{},"max_output_tokens":null,"max_tool_calls":null,"service_tier":"auto","truncation":"disabled","image":{"context_compression":"enabled"}},"safety_buffering":false}

event: response.in_progress
data: {"type":"response.in_progress","sequence_number":1,"response":{"input_transformations":[],"id":"resp_04251f2bd4cbff81016b21125ede0487d1ade0867fea6608c0","object":"response","created_at":1797329503,"completed_at":null,"status":"in_progress","background":false,"frequency_penalty":0.0,"presence_penalty":0.0,"moderation":null,"model":"codex/gpt-6.3-astra","access_programs":{"cyber":"standard"},"previous_response_id":null,"instructions":null,"output":[],"error":null,"incomplete_details":null,"tools":[{"type":"function","name":"open_app","description":"Open an app","parameters":{"additionalProperties":false,"properties":{"name":{"type":"string"}},"required":["name"],"type":"object"},"output_schema":null,"strict":true}],"tool_choice":"required","parallel_tool_calls":true,"prompt_cache_key":"redacted","prompt_cache_retention":"24h","text":{"format":{"type":"text"},"verbosity":"medium"},"top_p":1.0,"top_logprobs":0,"temperature":1.0,"reasoning":{"effort":"low","summary":"detailed","context":"all_turns","mode":"standard"},"user":null,"usage":null,"tool_usage":{"image_gen":{"input_tokens":0,"output_tokens":0,"total_tokens":0,"input_tokens_details":{"text_tokens":0,"image_tokens":0},"output_tokens_details":{"image_tokens":0,"text_tokens":0}},"web_search":{"num_requests":0}},"safety_identifier":"user-redacted","store":false,"metadata":{},"max_output_tokens":null,"max_tool_calls":null,"service_tier":"auto","truncation":"disabled","image":{"context_compression":"enabled"}},"safety_buffering":false}

event: response.output_item.added
data: {"type":"response.output_item.added","sequence_number":2,"output_index":0,"item":{"type":"message","id":"msg_04251f2bd4cbff81016b21125f9b1087d1be12f15ad20aae70","role":"assistant","status":"in_progress","content":[],"phase":"commentary"}}

event: response.content_part.added
data: {"type":"response.content_part.added","sequence_number":3,"item_id":"msg_04251f2bd4cbff81016b21125f9b1087d1be12f15ad20aae70","output_index":0,"content_index":0,"part":{"type":"output_text","text":"","annotations":[],"logprobs":[]}}

event: response.output_text.delta
data: {"content_index":0,"delta":"I","item_id":"msg_04251f2bd4cbff81016b21125f9b1087d1be12f15ad20aae70","logprobs":[],"obfuscation":"uyN1P8AM12YZQJr","output_index":0,"safety_buffering":false,"sequence_number":4,"type":"response.output_text.delta"}

event: response.output_text.delta
data: {"content_index":0,"delta":"’ll","item_id":"msg_04251f2bd4cbff81016b21125f9b1087d1be12f15ad20aae70","logprobs":[],"obfuscation":"oogISRosUpfTv","output_index":0,"safety_buffering":false,"sequence_number":5,"type":"response.output_text.delta"}

event: response.output_text.delta
data: {"content_index":0,"delta":" open","item_id":"msg_04251f2bd4cbff81016b21125f9b1087d1be12f15ad20aae70","logprobs":[],"obfuscation":"rPjEUgpbxRO","output_index":0,"safety_buffering":false,"sequence_number":6,"type":"response.output_text.delta"}

event: response.output_text.delta
data: {"content_index":0,"delta":" Notes","item_id":"msg_04251f2bd4cbff81016b21125f9b1087d1be12f15ad20aae70","logprobs":[],"obfuscation":"tGPt1CoH3H","output_index":0,"safety_buffering":false,"sequence_number":7,"type":"response.output_text.delta"}

event: response.output_text.delta
data: {"content_index":0,"delta":" now","item_id":"msg_04251f2bd4cbff81016b21125f9b1087d1be12f15ad20aae70","logprobs":[],"obfuscation":"vR2uOBmohV3z","output_index":0,"safety_buffering":false,"sequence_number":8,"type":"response.output_text.delta"}

event: response.output_text.delta
data: {"content_index":0,"delta":".","item_id":"msg_04251f2bd4cbff81016b21125f9b1087d1be12f15ad20aae70","logprobs":[],"obfuscation":"vfiL60TnJqaHk9D","output_index":0,"safety_buffering":false,"sequence_number":9,"type":"response.output_text.delta"}

event: response.output_text.done
data: {"type":"response.output_text.done","sequence_number":10,"item_id":"msg_04251f2bd4cbff81016b21125f9b1087d1be12f15ad20aae70","output_index":0,"content_index":0,"text":"I’ll open Notes now.","logprobs":[]}

event: response.content_part.done
data: {"type":"response.content_part.done","sequence_number":11,"item_id":"msg_04251f2bd4cbff81016b21125f9b1087d1be12f15ad20aae70","output_index":0,"content_index":0,"part":{"type":"output_text","text":"I’ll open Notes now.","annotations":[],"logprobs":[]}}

event: response.output_item.done
data: {"type":"response.output_item.done","sequence_number":12,"output_index":0,"item":{"type":"message","id":"msg_04251f2bd4cbff81016b21125f9b1087d1be12f15ad20aae70","role":"assistant","status":"completed","content":[{"type":"output_text","text":"I’ll open Notes now.","annotations":[],"logprobs":[]}],"phase":"commentary"}}

event: response.output_item.added
data: {"type":"response.output_item.added","sequence_number":13,"output_index":1,"item":{"type":"function_call","id":"fc_04251f2bd4cbff81016b21125fe9e487d19f2cc7c8c20dc861","call_id":"call_ce031949cb9e490d89bda290835d0735","name":"open_app","arguments":"","status":"in_progress"}}

event: response.function_call_arguments.delta
data: {"type":"response.function_call_arguments.delta","sequence_number":14,"item_id":"fc_04251f2bd4cbff81016b21125fe9e487d19f2cc7c8c20dc861","output_index":1,"delta":"{\"","obfuscation":"iyvRkeHoJnzwsT"}

event: response.function_call_arguments.delta
data: {"type":"response.function_call_arguments.delta","sequence_number":15,"item_id":"fc_04251f2bd4cbff81016b21125fe9e487d19f2cc7c8c20dc861","output_index":1,"delta":"name","obfuscation":"dZRJ7gDBljY5"}

event: response.function_call_arguments.delta
data: {"type":"response.function_call_arguments.delta","sequence_number":16,"item_id":"fc_04251f2bd4cbff81016b21125fe9e487d19f2cc7c8c20dc861","output_index":1,"delta":"\":\"","obfuscation":"8h9eh8OnT4OeN"}

event: response.function_call_arguments.delta
data: {"type":"response.function_call_arguments.delta","sequence_number":17,"item_id":"fc_04251f2bd4cbff81016b21125fe9e487d19f2cc7c8c20dc861","output_index":1,"delta":"Notes","obfuscation":"3608J1zroqn"}

event: response.function_call_arguments.delta
data: {"type":"response.function_call_arguments.delta","sequence_number":18,"item_id":"fc_04251f2bd4cbff81016b21125fe9e487d19f2cc7c8c20dc861","output_index":1,"delta":"\"}","obfuscation":"uTe2BN9UTauKCz"}

event: response.function_call_arguments.done
data: {"type":"response.function_call_arguments.done","sequence_number":19,"item_id":"fc_04251f2bd4cbff81016b21125fe9e487d19f2cc7c8c20dc861","output_index":1,"arguments":"{\"name\":\"Notes\"}"}

event: response.output_item.done
data: {"type":"response.output_item.done","sequence_number":20,"output_index":1,"item":{"type":"function_call","id":"fc_04251f2bd4cbff81016b21125fe9e487d19f2cc7c8c20dc861","call_id":"call_ce031949cb9e490d89bda290835d0735","name":"open_app","arguments":"{\"name\":\"Notes\"}","status":"completed"}}

event: response.completed
data: {"type":"response.completed","sequence_number":22,"response":{"input_transformations":[],"id":"resp_04251f2bd4cbff81016b21125ede0487d1ade0867fea6608c0","object":"response","created_at":1797329503,"completed_at":1797329504,"status":"completed","background":false,"frequency_penalty":0.0,"presence_penalty":0.0,"moderation":null,"model":"codex/gpt-6.3-astra","access_programs":{"cyber":"standard"},"previous_response_id":null,"instructions":null,"output":[{"type":"message","id":"msg_04251f2bd4cbff81016b21125f9b1087d1be12f15ad20aae70","role":"assistant","status":"completed","content":[{"type":"output_text","text":"I’ll open Notes now.","annotations":[],"logprobs":[]}],"phase":"commentary"},{"type":"function_call","id":"fc_04251f2bd4cbff81016b21125fe9e487d19f2cc7c8c20dc861","call_id":"call_ce031949cb9e490d89bda290835d0735","name":"open_app","arguments":"{\"name\":\"Notes\"}","status":"completed"}],"error":null,"incomplete_details":null,"tools":[{"type":"function","name":"open_app","description":"Open an app","parameters":{"additionalProperties":false,"properties":{"name":{"type":"string"}},"required":["name"],"type":"object"},"output_schema":null,"strict":true}],"tool_choice":"required","parallel_tool_calls":true,"prompt_cache_key":"redacted","prompt_cache_retention":"24h","text":{"format":{"type":"text"},"verbosity":"medium"},"top_p":1.0,"top_logprobs":0,"temperature":1.0,"reasoning":{"effort":"low","summary":"detailed","context":"all_turns","mode":"standard"},"user":null,"usage":{"input_tokens":3518,"input_tokens_details":{"cached_tokens":3392,"cache_write_tokens":0},"output_tokens":31,"output_tokens_details":{"reasoning_tokens":0},"total_tokens":3549},"tool_usage":{"image_gen":{"input_tokens":0,"output_tokens":0,"total_tokens":0,"input_tokens_details":{"text_tokens":0,"image_tokens":0},"output_tokens_details":{"image_tokens":0,"text_tokens":0}},"web_search":{"num_requests":0}},"safety_identifier":"user-redacted","store":false,"metadata":{},"max_output_tokens":null,"max_tool_calls":null,"service_tier":"default","truncation":"disabled","image":{"context_compression":"enabled"}},"safety_buffering":false}
"""#

    /// A `generate: false` staging request: created, in_progress, completed, no output.
    static let staged = #"""
event: response.created
data: {"type":"response.created","sequence_number":0,"response":{"input_transformations":[],"id":"resp_069057edc1b19aa2016b2112617c5487d1bdb9a059b7a28c69","object":"response","created_at":1797329505,"completed_at":null,"status":"in_progress","background":false,"frequency_penalty":0.0,"presence_penalty":0.0,"moderation":null,"generate":false,"model":"codex/gpt-6.3-astra","access_programs":{"cyber":"standard"},"previous_response_id":null,"instructions":null,"output":[],"error":null,"incomplete_details":null,"tools":[],"tool_choice":"auto","parallel_tool_calls":true,"prompt_cache_key":"redacted","prompt_cache_retention":"24h","text":{"format":{"type":"text"},"verbosity":"medium"},"top_p":1.0,"top_logprobs":0,"temperature":1.0,"reasoning":{"effort":"low","summary":"detailed","context":"all_turns","mode":"standard"},"user":null,"usage":null,"tool_usage":{"image_gen":{"input_tokens":0,"output_tokens":0,"total_tokens":0,"input_tokens_details":{"text_tokens":0,"image_tokens":0},"output_tokens_details":{"image_tokens":0,"text_tokens":0}},"web_search":{"num_requests":0}},"safety_identifier":"user-redacted","store":false,"metadata":{},"max_output_tokens":null,"max_tool_calls":null,"service_tier":"auto","truncation":"disabled","image":{"context_compression":"enabled"}}}

event: response.in_progress
data: {"type":"response.in_progress","sequence_number":1,"response":{"input_transformations":[],"id":"resp_069057edc1b19aa2016b2112617c5487d1bdb9a059b7a28c69","object":"response","created_at":1797329505,"completed_at":null,"status":"in_progress","background":false,"frequency_penalty":0.0,"presence_penalty":0.0,"moderation":null,"generate":false,"model":"codex/gpt-6.3-astra","access_programs":{"cyber":"standard"},"previous_response_id":null,"instructions":null,"output":[],"error":null,"incomplete_details":null,"tools":[],"tool_choice":"auto","parallel_tool_calls":true,"prompt_cache_key":"redacted","prompt_cache_retention":"24h","text":{"format":{"type":"text"},"verbosity":"medium"},"top_p":1.0,"top_logprobs":0,"temperature":1.0,"reasoning":{"effort":"low","summary":"detailed","context":"all_turns","mode":"standard"},"user":null,"usage":null,"tool_usage":{"image_gen":{"input_tokens":0,"output_tokens":0,"total_tokens":0,"input_tokens_details":{"text_tokens":0,"image_tokens":0},"output_tokens_details":{"image_tokens":0,"text_tokens":0}},"web_search":{"num_requests":0}},"safety_identifier":"user-redacted","store":false,"metadata":{},"max_output_tokens":null,"max_tool_calls":null,"service_tier":"auto","truncation":"disabled","image":{"context_compression":"enabled"}}}

event: response.completed
data: {"type":"response.completed","sequence_number":2,"response":{"input_transformations":[],"id":"resp_069057edc1b19aa2016b2112617c5487d1bdb9a059b7a28c69","object":"response","created_at":1797329505,"completed_at":1797329505,"status":"completed","background":false,"frequency_penalty":0.0,"presence_penalty":0.0,"moderation":null,"generate":false,"model":"codex/gpt-6.3-astra","access_programs":{"cyber":"standard"},"previous_response_id":null,"instructions":null,"output":[],"error":null,"incomplete_details":null,"tools":[],"tool_choice":"auto","parallel_tool_calls":true,"prompt_cache_key":"redacted","prompt_cache_retention":"24h","text":{"format":{"type":"text"},"verbosity":"medium"},"top_p":1.0,"top_logprobs":0,"temperature":1.0,"reasoning":{"effort":"low","summary":"detailed","context":"all_turns","mode":"standard"},"user":null,"usage":{"input_tokens":3485,"input_tokens_details":{"cached_tokens":0,"cache_write_tokens":0,"cache_write_tokens_details":{"ttl_30m_tokens":0,"ttl_12h_tokens":0}},"output_tokens":0,"output_tokens_details":{"reasoning_tokens":0},"total_tokens":3485},"tool_usage":{"image_gen":{"input_tokens":0,"output_tokens":0,"total_tokens":0,"input_tokens_details":{"text_tokens":0,"image_tokens":0},"output_tokens_details":{"image_tokens":0,"text_tokens":0}},"web_search":{"num_requests":0}},"safety_identifier":"user-redacted","store":false,"metadata":{},"max_output_tokens":null,"max_tool_calls":null,"service_tier":"auto","truncation":"disabled","image":{"context_compression":"enabled"}}}
"""#

    /// HTTP 400 body when `previous_response_id` is unknown.
    static let previousMissing = #"""
{"error":{"code":"previous_response_not_found","message":"Previous response with id 'resp_doesnotexist' not found.","param":"previous_response_id","type":"invalid_request_error"}}
"""#

    /// HTTP 400 body for unreadable audio.
    static let badAudio = #"""
{"error":{"message":"ChatGPT: We couldn't read the audio input. (HTTP 400, invalid_audio_data)","type":"invalid_request_error","param":"input","code":"invalid_audio_data"}}
"""#
}

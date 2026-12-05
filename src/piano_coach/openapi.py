OPENAPI_SCHEMA = {
    "openapi": "3.0.3",
    "info": {
        "title": "Piano Coach API",
        "version": "1.0.0",
        "description": (
            "API đọc thông tin có thể xác minh từ project GarageBand. "
            "Dữ liệu luyện tập chưa giải mã được sẽ được trả về null."
        ),
    },
    "paths": {
        "/hello": {
            "get": {
                "summary": "Hello World",
                "responses": {
                    "200": {
                        "description": "Lời chào từ service.",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {"message": {"type": "string"}},
                                },
                                "example": {"message": "Hello, world!"},
                            }
                        },
                    }
                },
            }
        },
        "/health": {
            "get": {
                "summary": "Kiểm tra trạng thái service",
                "responses": {
                    "200": {
                        "description": "Service đang hoạt động.",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "status": {"type": "string", "example": "ok"},
                                        "service": {
                                            "type": "string",
                                            "example": "piano-coach",
                                        },
                                    },
                                },
                            }
                        },
                    }
                },
            }
        },
        "/midi/upload": {
            "post": {
                "summary": "Phân tích project GarageBand",
                "description": (
                    "Nhận đúng một file ZIP qua multipart field `file`. "
                    "File `.band` trên macOS cần được nén thành ZIP trước khi upload. "
                    "Sau khi phân tích, service lưu `.band`, `.mid` và ma trận CSV trong `data/`; "
                    "đường dẫn tương đối và số lượng sự kiện nằm trong trường `artifacts`."
                ),
                "parameters": [
                    {
                        "name": "alternative",
                        "in": "query",
                        "required": False,
                        "description": "Chọn alternative trong project, ví dụ `000`.",
                        "schema": {"type": "string"},
                    },
                    {
                        "name": "include_candidates",
                        "in": "query",
                        "required": False,
                        "description": "Thêm tối đa 100 chuỗi UTF-8 tìm thấy trong ProjectData.",
                        "schema": {"type": "boolean", "default": False},
                    },
                ],
                "requestBody": {
                    "required": True,
                    "content": {
                        "multipart/form-data": {
                            "schema": {
                                "type": "object",
                                "required": ["file"],
                                "properties": {
                                    "file": {
                                        "type": "string",
                                        "format": "binary",
                                        "description": "ZIP chứa project GarageBand.",
                                    }
                                },
                            }
                        }
                    },
                },
                "responses": {
                    "200": {
                        "description": (
                            "Kết quả phân tích. Một số trường chưa giải mã được có thể null."
                        ),
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "schema_version": {"type": "string"},
                                        "status": {"type": "string", "example": "partial"},
                                        "analyzed_at": {"type": "string", "format": "date-time"},
                                        "project": {"type": "object"},
                                        "metrics": {"type": "object"},
                                        "metadata": {"type": "object"},
                                        "project_data": {"type": "object"},
                                        "audio_files": {
                                            "type": "array",
                                            "items": {"type": "object"},
                                        },
                                        "practice": {"type": "object"},
                                        "artifacts": {
                                            "type": "object",
                                            "description": (
                                                "Các file dưới data/ và thống kê MIDI/ma trận."
                                            ),
                                        },
                                        "warnings": {"type": "array", "items": {"type": "string"}},
                                    },
                                }
                            }
                        },
                    },
                    "400": {"$ref": "#/components/responses/ApiError"},
                    "405": {"$ref": "#/components/responses/ApiError"},
                    "413": {"$ref": "#/components/responses/ApiError"},
                    "415": {"$ref": "#/components/responses/ApiError"},
                    "422": {"$ref": "#/components/responses/ApiError"},
                    "500": {"$ref": "#/components/responses/ApiError"},
                },
            }
        },
    },
    "components": {
        "responses": {
            "ApiError": {
                "description": "Request không hợp lệ hoặc không thể phân tích file.",
                "content": {
                    "application/json": {
                        "schema": {
                            "type": "object",
                            "properties": {
                                "error": {
                                    "type": "object",
                                    "properties": {
                                        "code": {"type": "string"},
                                        "message": {"type": "string"},
                                    },
                                }
                            },
                        },
                        "example": {
                            "error": {"code": "missing_file", "message": "Cần đúng một file."}
                        },
                    }
                },
            }
        }
    },
}

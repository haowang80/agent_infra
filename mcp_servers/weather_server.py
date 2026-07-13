"""
Weather MCP Server — 演示用 MCP Server

实现最小 MCP 协议：
  - initialize          : 握手
  - notifications/initialized : 客户端就绪通知
  - tools/list          : 暴露 get_weather 工具
  - tools/call          : 执行 get_weather

通信方式: stdio，每行一个 JSON-RPC 消息。
运行: python mcp_servers/weather_server.py
"""
import json
import sys


def send_message(msg: dict) -> None:
    """向 stdout 写入一条 JSON-RPC 消息并立即刷新"""
    print(json.dumps(msg, ensure_ascii=False), flush=True)


def handle_initialize(request_id) -> None:
    """响应 initialize 请求"""
    send_message({
        "jsonrpc": "2.0",
        "id": request_id,
        "result": {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "weather-mcp-server", "version": "1.0.0"},
        },
    })


def handle_list_tools(request_id) -> None:
    """响应 tools/list 请求"""
    send_message({
        "jsonrpc": "2.0",
        "id": request_id,
        "result": {
            "tools": [
                {
                    "name": "get_weather",
                    "description": "查询指定城市的当前天气",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "city": {
                                "type": "string",
                                "description": "城市名称，例如 Beijing、Shanghai",
                            },
                            "unit": {
                                "type": "string",
                                "enum": ["C", "F"],
                                "description": "温度单位",
                            },
                        },
                        "required": ["city"],
                    },
                }
            ]
        },
    })


def handle_call_tool(request_id, params: dict) -> None:
    """响应 tools/call 请求"""
    name = params.get("name")
    args = params.get("arguments", {})

    if name == "get_weather":
        city = args.get("city", "unknown")
        unit = args.get("unit", "C")

        # 模拟天气数据
        weather_db = {
            "beijing":  {"temp": 28, "condition": "sunny", "humidity": "40%"},
            "shanghai": {"temp": 25, "condition": "cloudy", "humidity": "65%"},
            "hangzhou": {"temp": 26, "condition": "rainy", "humidity": "80%"},
        }
        data = weather_db.get(city.lower(), {"temp": 22, "condition": "unknown", "humidity": "50%"})

        temp = data["temp"]
        if unit == "F":
            temp = int(temp * 9 / 5 + 32)

        text = (
            f"{city} 当前天气：{data['condition']}，"
            f"气温 {temp}°{unit}，湿度 {data['humidity']}。"
        )

        send_message({
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "content": [{"type": "text", "text": text}],
                "isError": False,
            },
        })
    else:
        send_message({
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "content": [{"type": "text", "text": f"Unknown tool: {name}"}],
                "isError": True,
            },
        })


def main():
    """主循环：逐行读取 stdin 的 JSON-RPC 消息"""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue

        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue

        method = msg.get("method")
        request_id = msg.get("id")

        if method == "initialize":
            handle_initialize(request_id)
        elif method == "notifications/initialized":
            # 通知无需回复
            pass
        elif method == "tools/list":
            handle_list_tools(request_id)
        elif method == "tools/call":
            handle_call_tool(request_id, msg.get("params", {}))
        else:
            # 未知方法返回错误
            if request_id is not None:
                send_message({
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                })


if __name__ == "__main__":
    main()

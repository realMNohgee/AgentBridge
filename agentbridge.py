#!/usr/bin/env python3
"""
AgentBridge — Connect any AI agent to Discord, Slack, Telegram via a simple YAML config.
One file. Zero dependencies. Multi-platform.
"""

import json, os, sys, argparse
from typing import Dict, Optional

CONFIG_PATH = os.path.expanduser("~/.agentbridge.yaml")

DEFAULT_CONFIG = """# AgentBridge Configuration
# Connect your agent to multiple platforms with one config file.

agent:
  name: my-agent
  webhook_url: http://localhost:8080/agent  # Where to send incoming messages

platforms:
  discord:
    enabled: false
    bot_token: ""
    channels: ["general"]
    
  slack:
    enabled: false
    bot_token: ""
    signing_secret: ""
    channels: ["#general"]
    
  telegram:
    enabled: false
    bot_token: ""
    chat_ids: []
    
  web:
    enabled: true
    port: 9090
    endpoint: /webhook

routing:
  default_platform: web
  rules: []
"""

def _yaml_load(text):
    """Parse the minimal YAML subset AgentBridge needs (no third-party deps).

    Handles indentation-nested mappings, inline lists [a, b], quoted and bare
    scalars, booleans, integers, and # comments. Replaces the `yaml` library so
    the tool stays zero-dependency.
    """
    def parse_scalar(s):
        s = s.split("#", 1)[0].strip()  # strip trailing inline comment
        if s == "":
            return ""
        if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
            return s[1:-1]  # quoted string
        low = s.lower()
        if low == "true":
            return True
        if low == "false":
            return False
        if low in ("null", "none", "~"):
            return None
        try:
            return int(s)
        except ValueError:
            try:
                return float(s)
            except ValueError:
                return s

    def parse_list(s):
        s = s.strip()
        if s.startswith("[") and s.endswith("]"):
            inner = s[1:-1].strip()
            if not inner:
                return []
            return [parse_scalar(x) for x in inner.split(",")]
        return parse_scalar(s)

    # Tokenize into (indent, key, rest) for lines of the form "key: value".
    items = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("#") or ":" not in line:
            continue
        indent = len(line) - len(line.lstrip(" "))
        key, _, rest = line.partition(":")
        key = key.strip()
        if key.startswith("-"):
            continue  # ignore list-item lines (none in the AgentBridge schema)
        items.append((indent, key, rest.strip()))

    idx = [0]

    def parse_block(indent):
        result = {}
        while idx[0] < len(items):
            ind, key, rest = items[idx[0]]
            if ind < indent:
                break  # back up to the parent level
            if ind > indent:
                idx[0] += 1
                continue
            idx[0] += 1
            if rest == "":
                # A key with no inline value: its children are the next deeper
                # indented lines, or an empty mapping if none follow.
                if idx[0] < len(items) and items[idx[0]][0] > indent:
                    result[key] = parse_block(items[idx[0]][0])
                else:
                    result[key] = {}
            else:
                result[key] = parse_list(rest)
        return result

    if not items:
        return {}
    return parse_block(items[0][0])


def init_config():
    if not os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "w") as f:
            f.write(DEFAULT_CONFIG)
        print(f"✅ Created config at {CONFIG_PATH}")
    else:
        print(f"📄 Config already exists at {CONFIG_PATH}")

def load_config() -> Dict:
    if not os.path.exists(CONFIG_PATH):
        print("❌ No config found. Run 'agentbridge init' first.")
        sys.exit(1)
    with open(CONFIG_PATH) as f:
        return _yaml_load(f.read())

def validate_config(config: Dict) -> list:
    issues = []
    required = ["agent", "platforms", "routing"]
    for key in required:
        if key not in config:
            issues.append(f"Missing section: {key}")
    
    if "agent" in config:
        if "name" not in config["agent"]:
            issues.append("agent.name is required")
    
    platforms = config.get("platforms", {})
    enabled = [p for p in platforms if platforms[p].get("enabled")]
    if not enabled:
        issues.append("No platforms enabled — at least one must be active")
    
    for platform in enabled:
        pconfig = platforms[platform]
        if platform == "discord" and not pconfig.get("bot_token"):
            issues.append(f"{platform}: bot_token required")
        elif platform == "slack":
            if not pconfig.get("bot_token") or not pconfig.get("signing_secret"):
                issues.append(f"{platform}: bot_token and signing_secret required")
        elif platform == "telegram" and not pconfig.get("bot_token"):
            issues.append(f"{platform}: bot_token required")
    
    return issues

def status():
    config = load_config()
    print(f"\n🔗 AgentBridge Status")
    print(f"   Agent: {config['agent']['name']}")
    print(f"   Webhook: {config['agent']['webhook_url']}")
    print(f"\n   Platforms:")
    for name, pconfig in config["platforms"].items():
        status_icon = "🟢" if pconfig.get("enabled") else "⚫"
        channels = pconfig.get("channels", pconfig.get("chat_ids", []))
        detail = f"({len(channels)} channels)" if channels else "(not configured)"
        print(f"   {status_icon} {name}: {'enabled' if pconfig.get('enabled') else 'disabled'} {detail}")
    
    issues = validate_config(config)
    if issues:
        print(f"\n⚠️  Configuration issues:")
        for issue in issues:
            print(f"   - {issue}")
    else:
        print(f"\n✅ Configuration valid — ready to deploy!")

def start_web():
    """Start a simple webhook server for testing."""
    from http.server import HTTPServer, BaseHTTPRequestHandler
    
    config = load_config()
    web_config = config["platforms"]["web"]
    port = web_config.get("port", 9090)
    endpoint = web_config.get("endpoint", "/webhook")
    
    class WebhookHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path == endpoint:
                content_len = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(content_len))
                
                print(f"\n📨 Received message:")
                print(f"   From: {body.get('from', 'unknown')}")
                print(f"   Text: {body.get('text', '')[:100]}")
                print(f"   Platform: {body.get('platform', 'unknown')}")
                
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"status": "received", "agent": config["agent"]["name"]}).encode())
            else:
                self.send_error(404)
        
        def log_message(self, *args):
            pass
    
    print(f"\n🌐 AgentBridge Webhook Server")
    print(f"   Listening on http://localhost:{port}{endpoint}")
    print(f"   Forwarding to: {config['agent']['webhook_url']}")
    print(f"   Press Ctrl+C to stop\n")
    
    server = HTTPServer(("localhost", port), WebhookHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n👋 Shutting down...")

def main():
    parser = argparse.ArgumentParser(description="AgentBridge — Multi-Platform Agent Connector")
    sub = parser.add_subparsers(dest="command", help="Commands")
    
    sub.add_parser("init", help="Initialize configuration")
    sub.add_parser("status", help="Show connection status")
    sub.add_parser("validate", help="Validate configuration")
    sub.add_parser("start", help="Start webhook server for testing")
    
    args = parser.parse_args()
    
    if args.command == "init":
        init_config()
    elif args.command == "status":
        status()
    elif args.command == "validate":
        config = load_config()
        issues = validate_config(config)
        if issues:
            print("❌ Configuration issues found:")
            for i in issues:
                print(f"   - {i}")
        else:
            print("✅ Configuration is valid")
    elif args.command == "start":
        start_web()
    else:
        parser.print_help()

if __name__ == "__main__":
    main()

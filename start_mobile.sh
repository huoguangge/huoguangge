#!/bin/bash
# 火灮阁 - 手机端启动脚本
# 启动后在同一WiFi下用手机浏览器访问

cd "$(dirname "$0")"

IP=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || echo "localhost")

echo ""
echo "  火灮阁"
echo "  ======"
echo ""
echo "  手机访问地址:"
echo "  http://$IP:5000"
echo ""
echo "  在手机 Chrome 浏览器打开后:"
echo "  点右上角 ⋮ → 添加到主屏幕"
echo "  即可像 App 一样使用"
echo ""

python3 app.py

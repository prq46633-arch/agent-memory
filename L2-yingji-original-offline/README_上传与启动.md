# 原项目集成版 · 离线服务器部署

本文件夹以 `agent memory/远端分支/main` 为源，保留其记忆、策略推荐、对话、观影反馈和前端业务代码。默认使用随包 DeepSeek-R1-Distill-Llama-8B Q4_K_M 本地 CPU 推理。

## 上传与启动

1. 将整个 `L2-yingji-original-offline` 文件夹上传到 Linux x86_64 服务器，例如 `/home/limenghan/L2-yingji-original-offline`。必须包含 images 和 models 中的大文件。
2. 服务器需要 Python 3.8+，建议至少 8 GiB 可用内存、10 GiB 可用磁盘空间。无需联网安装、API 密钥、Docker 或管理员权限。
3. 在 Xshell 中执行：

```bash
cd ~/L2-yingji-original-offline
sha256sum -c SHA256SUMS
python3 start-native.py
```

首次启动会校验模型并从随包镜像提取 Python、动态库和 llama.cpp。看到 `Yingji is ready` 后即可访问。CPU 模型处理一轮对话可能需要数分钟。

4. 在本机 Windows PowerShell 建立 SSH 转发：

```powershell
ssh -p 60042 -N -L 8765:127.0.0.1:8765 limenghan@222.199.207.10
```

5. 浏览器打开 `http://127.0.0.1:8765/`，首次使用按 Ctrl+F5。保持 Xshell 和转发窗口打开。服务器地址、SSH 端口和账号可按实际环境替换。

若旧服务已占用服务器 8765，可同时运行本包：

```bash
YINGJI_PORT=8766 python3 start-native.py
```

对应转发改为 `-L 8766:127.0.0.1:8766`，浏览器访问 `http://127.0.0.1:8766/`。

## 数据和停止

按 Ctrl+C 停止。本包首次运行创建自己的 `native-data/memories.db`，不会导入原项目或 L2-yingji 的用户记录。请备份整个 `native-data/`。`.native-runtime/` 是首次启动提取的缓存。更新代码时保留用户数据目录。

## 与原项目的差异

- 原业务代码来自 `远端分支/main`；逐文件 SHA-256 记录在 `SOURCE-MANIFEST.json`。
- 在线 DeepSeek 改为本地蒸馏 8B 模型。适配层使用适合该模型的提示词、JSON 输出约束、最多 8 个模型选片候选、1024 输出 token 上限及最多两次格式尝试；模型能力和结果不等同于在线服务。
- 保留原版分阶段抽取、意图判断、模型选片和回复流程。没有启用 L2-yingji 的 balanced 联合分析、快速规则选片或后续课堂对话修补。环境变量 YINGJI_PERFORMANCE 不会切换此包的流程。
- 前端 API 默认地址由固定 8002 改为当前页面来源，网页与 API 共用一个端口。
- 在线搜索关闭。片库取自原项目的 redial_v33.db，无法补充未收录的新片。
- 镜像仅用作 Python/依赖/llama.cpp 运行环境；业务后端、网页和片库均从本文件夹加载。

## 排查

```bash
curl -fsS http://127.0.0.1:8765/api/health
```

应显示 `release: original-offline-20261114`、`performance_mode: legacy` 和 `web_search: off`。若使用 8766，请相应替换端口。慢磁盘可用 `YINGJI_STARTUP_TIMEOUT=900 python3 start-native.py` 延长模型启动等待；线程数可用 `YINGJI_THREADS=8` 设置。

这是独立完整目录，不是用于覆盖 L2-yingji 的增量更新包。验证结果见 `验证报告.md`。

## 使用服务器现有 Qwen vLLM 服务

将更新后的 `start-native.py` 和 `deploy/local_model.py` 上传到同名位置，在运行 Qwen 的服务器上执行以下命令。`127.0.0.1` 指运行本项目的服务器。

```bash
cd ~/L2-yingji-original-offline
export LM_BACKEND=vllm
export VLLM_BASE_URL=http://127.0.0.1:9002/v1
export VLLM_MODEL_NAME=Qwen3-8B
export VLLM_API_KEY=sk-anything
python3 start-native.py
```

此模式使用随包 Python 运行环境，直接调用已有 vLLM 服务。模型名称必须与 `/v1/models` 返回的 `id` 完全一致，包含大小写。启动时会检查该模型是否存在。偏好抽取、意图判断、选片和回复统一使用这一配置，采用 JSON 输出并关闭 Qwen 思考模式。

可在服务器检查实际模型名称和接口是否可访问。

```bash
curl -fsS -H "Authorization: Bearer $VLLM_API_KEY" "$VLLM_BASE_URL/models"
```

网页端口转发和浏览器访问方式同前文。删除当前终端中的 `LM_BACKEND` 环境变量可恢复随包 DeepSeek 启动方式。本次适配尚待服务器实际推理验证。

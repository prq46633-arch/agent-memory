# Real依赖可复现性方案（14B-3H）

## 当前复现入口（14B-3P，2026-10-27）

③批准源码319ab0fcc77953d7f890bc125fe75036278d949e、Candidate v0.6已与
SafePost离线绑定；默认Mock，未进行真实API联调。
六包wheel及原始review-manifest.json、ARCHIVE_MANIFEST.md现已归档于
docs/strategy_recommendation/dependency_artifacts/，仅本地保留，不纳入默认Git提交。
不得移动、删除或改写原始材料。

Git交付入口：
- requirements-real-cp313-win32.txt：固定Real六包版本及SHA256，无extras。
- REAL_DEPENDENCY_MANIFEST.json：脱敏包名/版本/文件/URL/元数据/摘要，无本机路径。
- 既有requirements-api.txt和requirements-api-dev.txt不扩大Mock基础依赖。

这是Real的依赖闭包：直接依赖requests、python-dotenv；requests无extra必需依赖
charset-normalizer、idna、urllib3、certifi。它不覆盖API/test、Python解释器或pip。
API/dev文件仍为范围约束，不是完整锁。本轮没有新建venv、安装或下载依赖，
不能声称完整新环境复现成功。

### 以后获准重建时执行（本轮未执行安装）

唯一已核验目标：CPython 3.13.7、32位Windows。五个wheel为py3-none-any，
charset-normalizer为cp313-cp313-win32。其他平台/ABI必须重新审查wheel与摘要。
明确指定新venv解释器$python和本地批准六包目录$wheelhouse，不扫描个人主目录。
只有清单没有wheel不能离线安装；目标venv已存在时不得覆盖。

~~~powershell
& $python -B -c "import sys,struct; assert sys.version_info[:3] == (3,13,7); assert struct.calcsize('P')*8 == 32"
& $python -m pip --isolated --disable-pip-version-check --no-cache-dir install --no-index --find-links $wheelhouse --only-binary=:all: --require-hashes -r requirements-real-cp313-win32.txt
& $python -m pip check
~~~

先逐文件核对公开清单SHA256并记录安装前后包元数据；不自动升级/降级其他包。
现有idna==3.20和certifi==2026.10.19保持，版本不符先停止。新环境还需另行
批准API/test完整闭包及安装文件，六包文件不能替代它。
预检必须传transport_policy与匹配profile；静态通过不代表模型可用。
然后按OFFLINE_FIXED_SOURCE_TESTS.md运行批准的隔离测试，不直接导入③读取凭据。
真实TLS、Uvicorn、供应商、费用、取消与生产故障恢复须独立授权。

## 以下为14B-3H历史核验材料

后续已完成本地归档及上述依赖声明；下文“临时/未归档/锁文件未创建”
只描述14B-3H当时状态。保留历史日期、测试数量及原结论，不作为当前指令。

审查批次：2026-10-25。基线HEAD：5fda76be5792eb9fd86342620e7963560e022869。本轮仅静态检查和新增文档，没有安装、下载、运行测试或网络验证。

## 当前证据

解释器：<approved-venv-python>；Python 3.13.7，32位Windows。通过importlib.metadata读取版本，未导入③或执行dotenv。下列wheel本轮重新计算SHA256，并读取ZIP中的METADATA/WHEEL；与review-manifest.json一致，安装版本与wheel版本一致。来源URL是14B-3C-2保存的官方PyPI文件URL，本轮只核对本地记录，没有重新在线核验来源或发布者身份。wheel哈希不等于已安装目录完整性证明。

材料目录：<historical-private-wheel-review-directory>。六个wheel和review-manifest.json均仍可读取；临时目录可被系统清理，不是长期交付位置。本轮不复制或归档这些文件。本文件保存清单文本，尚未形成机器可执行锁文件或仓库wheel归档。

## 六包清单

### requests==2.34.2

- 关系：③直接依赖。
- 当前安装：2.34.2；本轮wheel哈希匹配：true。
- 文件：requests-2.34.2-py3-none-any.whl
- SHA256：2a0d60c172f83ac6ab31e4554906c0f3b3588d37b5cb939b1c061f4907e278e0
- 来源：[官方文件URL](https://files.pythonhosted.org/packages/a0/f4/c67b0b3f1b9245e8d266f0f112c500d50e5b4e83cb6f3b71b6528104182a/requests-2.34.2-py3-none-any.whl)
- Requires-Python：>=3.10
- 标签：Tag: py3-none-any
- 完整Requires-Dist（包括不安装的可选extras）：

~~~text
charset_normalizer<4,>=2
idna<4,>=2.5
urllib3<3,>=1.26
certifi>=2023.5.7
PySocks!=1.5.7,>=1.5.6; extra == "socks"
chardet<8,>=3.0.2; extra == "use-chardet-on-py3"
~~~

### python-dotenv==1.2.4

- 关系：③直接依赖。
- 当前安装：1.2.4；本轮wheel哈希匹配：true。
- 文件：python_dotenv-1.2.4-py3-none-any.whl
- SHA256：42269a8a5b3fd54ffa6f3d84b18abed50064717576b4ecf03dc4a55d8aa04fdc
- 来源：[官方文件URL](https://files.pythonhosted.org/packages/60/d1/38f3a3405989a89ac18390803e70c6ad7c7760da4f9b83cbeca0c44a0c72/python_dotenv-1.2.4-py3-none-any.whl)
- Requires-Python：>=3.10
- 标签：Tag: py3-none-any
- 完整Requires-Dist（包括不安装的可选extras）：

~~~text
click>=5.0; extra == "cli"
~~~

### charset-normalizer==3.5.2

- 关系：requests必需传递依赖。
- 当前安装：3.5.2；本轮wheel哈希匹配：true。
- 文件：charset_normalizer-3.5.2-cp313-cp313-win32.whl
- SHA256：2b7b3bbfb4fe8ef40600792d762fbaa9057559f9d3fad209525b7a22b99e91fd
- 来源：[官方文件URL](https://files.pythonhosted.org/packages/4f/de/6435e18d1aaa5d910b896d551411c96af1f42a0c56c29afc2016c61ccc2e/charset_normalizer-3.5.2-cp313-cp313-win32.whl)
- Requires-Python：>=3.7
- 标签：Tag: cp313-cp313-win32
- 完整Requires-Dist（包括不安装的可选extras）：

~~~text
(无)
~~~

### idna==3.20

- 关系：requests必需传递依赖。
- 当前安装：3.20；本轮wheel哈希匹配：true。
- 文件：idna-3.20-py3-none-any.whl
- SHA256：ab7ae7122974553370f0bdb919e1a960b2cd1bc1ef0276416d896db81c14582c
- 来源：[官方文件URL](https://files.pythonhosted.org/packages/58/a2/bb081bab032533a855d44de1d56f8e8426114ff1ba5d1f07a438a0a654f8/idna-3.20-py3-none-any.whl)
- Requires-Python：>=3.9
- 标签：Tag: py3-none-any
- 完整Requires-Dist（包括不安装的可选extras）：

~~~text
ruff >= 0.16.0 ; extra == "all"
mypy >= 1.11.2 ; extra == "all"
ty >= 0.0.37 ; extra == "all"
pytest >= 8.3.2 ; extra == "all"
hypothesis >= 6.141.1 ; extra == "all"
coverage >= 7.10.0 ; extra == "all"
~~~

### urllib3==2.8.0

- 关系：requests必需传递依赖。
- 当前安装：2.8.0；本轮wheel哈希匹配：true。
- 文件：urllib3-2.8.0-py3-none-any.whl
- SHA256：0cf3cae568d36aa9576b28dfb35f11328f1cb974ca7647d9475ebb86c75ac6e3
- 来源：[官方文件URL](https://files.pythonhosted.org/packages/92/9d/c4e665119135114480843e7ab388fa94d8480650450e6f8e26b70d323a4c/urllib3-2.8.0-py3-none-any.whl)
- Requires-Python：>=3.10
- 标签：Tag: py3-none-any
- 完整Requires-Dist（包括不安装的可选extras）：

~~~text
brotli>=1.2.0; (platform_python_implementation == 'CPython') and extra == 'brotli'
brotlicffi>=1.2.0.0; (platform_python_implementation != 'CPython') and extra == 'brotli'
h2<5,>=4; extra == 'h2'
pysocks!=1.5.7,<2.0,>=1.5.6; extra == 'socks'
backports-zstd>=1.0.0; (python_version < '3.14') and extra == 'zstd'
~~~

### certifi==2026.10.19

- 关系：requests必需传递依赖。
- 当前安装：2026.10.19；本轮wheel哈希匹配：true。
- 文件：certifi-2026.10.19-py3-none-any.whl
- SHA256：42d35340cc5b9ba78e818ddbff0c5b1c2b779de448a340fd1b989f5fa8670e1b
- 来源：[官方文件URL](https://files.pythonhosted.org/packages/c4/51/29046e48f693c54e5b7412216d447a1d8362c9653148d98c02cdf65fa733/certifi-2026.10.19-py3-none-any.whl)
- Requires-Python：>=3.7
- 标签：Tag: py3-none-any
- 完整Requires-Dist（包括不安装的可选extras）：

~~~text
(无)
~~~

## 兼容性与闭包

固定③llm_utils.py的第三方import只有requests和dotenv；extractor使用标准库和同包call_llm。requests的四项无extra依赖构成这里的六包闭包。所有Requires-Python允许3.13.7；charset-normalizer的cp313-cp313-win32符合目标解释器，其余为py3-none-any。没有要求安装CLI、SOCKS、brotli、h2、zstd或开发extras。元数据兼容不等于运行时、供应商或所有组合验证。

requirements-api.txt仅包含fastapi>=0.115,<1.0、uvicorn>=0.30,<1.0；requirements-api-dev.txt引用前者并包含httpx>=0.27,<0.29、pytest>=8.3,<9.0。它们不是锁文件，也未声明上述六包。六包清单不能单独复现完整API及测试环境。历史14B-3C-3记录pip check通过；本轮没有重新执行pip check。重建时必须同时核验API/test依赖完整闭包及反向约束，不能假定现有环境永远兼容。

## 长期保存建议（未创建、需另行批准）

~~~text
requirements/real-cp313-win32-hashed.txt
requirements/api-dev-cp313-win32-hashed.txt
artifacts/dependencies/cp313-win32/review-manifest.json
artifacts/dependencies/cp313-win32/wheels/<六个固定wheel>
artifacts/dependencies/cp313-win32/README.md
~~~

可把wheel放在有访问控制、不可变版本和校验清单的长期发布附件，而不是Git；仓库记录持久下载地址和SHA256。保留原始METADATA/WHEEL、文件URL、获取批次、Python/ABI/平台、许可及依赖闭包说明。归档前再核验文件字节；不得从已安装目录反推原wheel哈希。临时材料丢失即标缺失，补取需授权。

## 离线复现流程（本轮未执行）

1. 批准新venv位置和归档操作；目标已存在时停止，不覆盖。确认Python安装文件来源、3.13.7及32位；解释器/pip本身的可复现材料仍需补齐。
2. 在授权后生成完整固定版本且逐包带--hash=sha256:值的锁文件；必须覆盖所有启用的传递依赖，不添加extras。六包hash使用上表；API/test闭包另行固定审核。
3. 核验本地wheel字节、METADATA约束及wheel兼容标签，拒绝任何缺失/多来源/哈希不符。只向安装器提供已批准wheelhouse。
4. 在新隔离环境执行以下模板；它不是当前可直接运行的已存在锁文件路径：

~~~powershell
& $newVenvPython -m pip --isolated --disable-pip-version-check --no-cache-dir install --no-index --find-links $approvedWheelhouse --only-binary=:all: --require-hashes -r $approvedHashedLock
& $newVenvPython -m pip check
~~~

不要使用未锁定索引、自动升级或通过--no-deps隐藏缺失闭包。比较安装前后包清单与批准范围。元数据、pip check、静态预检分别验收；后续固定源码Fake HTTP测试需获得导入授权并按OFFLINE_FIXED_SOURCE_TESTS.md在隔离子进程执行。静态预检不执行③，不证明真实模型可用。

历史证据：14B-3D固定专项32、HTTP89、④完整625、①545、②28通过；组间包含，不累加。14B-3G预检21、HTTP89及排除15项③执行测试后的回归子集631通过，不能称为完整④回归。本轮上述测试均未重跑。

依据：requirements-api*.txt、src/memory_extractor/llm_utils.py、api/real_preflight.py、OFFLINE_FIXED_SOURCE_TESTS.md、临时review-manifest.json及本轮wheel ZIP元数据。安装或归档操作均不属于本轮授权。

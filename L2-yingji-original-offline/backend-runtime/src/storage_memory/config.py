"""记忆模块的全部可调参数。

对应 09《记忆规则说明》第五部分。所有数值都是**初值**，用真实对话回放后再调。

为什么集中放在这里，而不是写在各条规则里：
1. 实验要对比不同参数（比如 k=5/10/20、三组打分权重），参数散在代码里就没法批量换。
2. 有几个值现在还定不下来（certainty 阈值要等③的抽取器跑出分布），
   先给初值、不写死，等数据到了只改这个文件，逻辑一行不用动。
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class MemoryConfig:
    # ---------- 写入：初始置信度 ----------
    # 按③给的 strength 换算（09 R2）。依据：对话里后面的话常修正前面的理解，
    # 所以初值不能太高，留出被强化的空间。
    initial_confidence: dict = field(
        default_factory=lambda: {"weak": 0.4, "medium": 0.6, "strong": 0.8}
    )
    # 直接导入 ReDial 问卷标注时用的初值（比对话来的低，因为抽查发现 6.3% 前后不一致）。
    # 暂不使用：目前画像靠跑对话生成，没有问卷导入这条路。
    questionnaire_confidence: float = 0.5

    # ---------- 写入：强化（09 R3） ----------
    # conf ← conf + (1 - conf) * alpha，增幅递减，不会顶到 1。
    reinforce_alpha: float = 0.3

    # ---------- 写入：升级（09 R6） ----------
    # 同一内容在几次不同会话中作为短期需求出现后，升级为长期。
    promote_after_sessions: int = 2

    # ---------- 会话结束：衰减与遗忘（09 R8、R9） ----------
    decay_enabled: bool = True
    forget_enabled: bool = False  # 默认只衰减不遗忘，两个开关分开便于做对比实验
    decay_gamma: float = 0.85  # 没用到的长期记忆每次会话结束乘以它
    forget_threshold: float = 0.2  # 低于它就标为 forgotten

    # ---------- 过滤（09 R0） ----------
    # ③对自己抽取的把握，低于这个值就拒收。
    # 待定：要等③的抽取器能跑，拿 50 段对话看 certainty 的分布再定。
    certainty_threshold: float = 0.5

    # ---------- 检索（09 第四部分） ----------
    default_k: int = 10  # 严格上限，已和④确认
    # score = w_relevance * 相关性 + w_confidence * 置信度 + w_recency * 新近度
    w_relevance: float = 0.5
    w_confidence: float = 0.3
    w_recency: float = 0.2

    # ---------- 会话 ----------
    # 超过这么久没有活动，下次 start_session 时补结束上一个会话（08 第三部分）。
    # 演示时可以调小，方便展示短期记忆过期。
    session_timeout_minutes: int = 30

    # ---------- 请求登记（08 第十二部分） ----------
    # 一个请求“处理中”超过这么多秒，begin_turn 的报错里带 stale=true。
    # 第一版只做标记，不允许别的执行者接管（④要求，2026-10-23）。
    request_stale_seconds: int = 120
    # complete_turn 接收的 response 序列化后的最大字节数（UTF-8）。
    max_response_bytes: int = 256 * 1024

    def __post_init__(self):
        """参数自检：错的参数比错的代码更难发现，所以在构造时就拦住。"""
        if not 0 < self.reinforce_alpha < 1:
            raise ValueError("reinforce_alpha 必须在 0 和 1 之间，否则强化会失效或越界")
        if not 0 < self.decay_gamma < 1:
            raise ValueError("decay_gamma 必须在 0 和 1 之间，否则记忆不会衰减或会变成负数")
        if not 0 <= self.forget_threshold <= 1:
            raise ValueError("forget_threshold 必须在 0 和 1 之间")
        if self.default_k < 1:
            raise ValueError("default_k 至少为 1")
        if self.request_stale_seconds < 1:
            raise ValueError("request_stale_seconds 至少为 1")
        if self.max_response_bytes < 1:
            raise ValueError("max_response_bytes 至少为 1")
        if self.promote_after_sessions < 1:
            raise ValueError("promote_after_sessions 至少为 1")
        for name, value in self.initial_confidence.items():
            if not 0 < value <= 1:
                raise ValueError(f"initial_confidence[{name}] 必须在 0 和 1 之间")


# 默认配置。代码里一律 from .config import DEFAULT_CONFIG，不要直接写数字。
DEFAULT_CONFIG = MemoryConfig()

"""网页内容清洗模块。所有抓取入口共用此约束条件。"""
import re


def clean_content(raw_html: str, source: str = "Web") -> str:
    """清洗网页正文：去导航/页脚/广告/公司信息，保留正文+话题摘要。"""

    # 1. 去 script / style / noscript
    text = re.sub(r'<(script|style|noscript)[^>]*>.*?</\1>', '', raw_html, flags=re.DOTALL | re.IGNORECASE)

    # 2. 去 HTML 标签，保留文本
    text = re.sub(r'<[^>]+>', ' ', text)

    # 3. 去多余空白
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)

    # 4. 去页脚/版权/联系方式垃圾
    garbage_patterns = [
        r'©\s*\d{4}.*?(?:\n|$)',
        r'版权所有.*?(?:\n|$)',
        r'All [Rr]ights [Rr]eserved.*?(?:\n|$)',
        r'公司地址[：:].*?(?:\n|$)',
        r'联系方式[：:].*?(?:\n|$)',
        r'ICP[备证].*?(?:\n|$)',
        r'营业执照.*?(?:\n|$)',
        r'举报.*?(?:\n|$)',
        r'投诉.*?(?:\n|$)',
        r'关于我们.*?(?:\n|$)',
        r'隐私政策.*?(?:\n|$)',
        r'用户协议.*?(?:\n|$)',
        r'客服电话[：:].*?(?:\n|$)',
        r'商务合作[：:].*?(?:\n|$)',
        r'创作中心.*?(?:\n|$)',
        r'业务合作.*?(?:\n|$)',
        r'经营许可证.*?(?:\n|$)',
        r'互联网.*?许可证.*?(?:\n|$)',
        r'社区规范.*?(?:\n|$)',
        r'用户反馈.*?(?:\n|$)',
        r'意见反馈.*?(?:\n|$)',
        r'帮助中心.*?(?:\n|$)',
        r'相关标签.*?(?:\n|$)',
        r'更多推荐.*?(?:\n|$)',
        r'APP内打开.*?(?:\n|$)',
        r'打开.*?App.*?(?:\n|$)',
        r'沪[^网].*?备.*?(?:\n|$)',
        r'增值电信.*?(?:\n|$)',
        r'网络文化.*?(?:\n|$)',
        r'广播电视.*?(?:\n|$)',
        r'入驻.*?(?:\n|$)',
        r'蒲公英.*?(?:\n|$)',
        r'MCN.*?(?:\n|$)',
        r'品牌合作.*?(?:\n|$)',
        r'公众号\s*[:：]\s*.+?(?:\n|$)',
        r'关注\s*.+?(?:\n|$)',
    ]
    for pat in garbage_patterns:
        text = re.sub(pat, '', text, flags=re.IGNORECASE)

    # 5. 去导航菜单类行（全是链接/短词的行）
    lines = text.split('\n')
    cleaned = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        # 过滤纯导航行：全是短词用 | 分隔
        if re.match(r'^([^\s]{1,6}\s*[\|/]\s*){3,}', line):
            continue
        # 过滤单行短链接
        if re.match(r'^https?://\S+$', line):
            continue
        cleaned.append(line)

    text = '\n'.join(cleaned)

    # 6. 处理 #话题 标签：提取并归纳
    hashtags = re.findall(r'#([^\s#]+)', text)
    if hashtags:
        # 去重，保留原文中的话题，但在末尾加一个归纳
        unique_tags = list(dict.fromkeys(hashtags))  # 去重保序
        tag_line = f"\n\n> 🏷️ 相关话题: {' · '.join(unique_tags[:10])}"
        text = re.sub(r'(#[^\s#]+\s*)+', '', text)  # 去原文中的话题标签
        text = text.strip() + tag_line

    # 7. 截断到 5000 字（核心内容优先）
    if len(text) > 5000:
        text = text[:5000] + '\n\n...（内容已截断）'

    return text.strip()

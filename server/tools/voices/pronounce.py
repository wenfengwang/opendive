"""Readings of Chinese interface words with polyphonic characters, and same-tone respellings that leave no choice.

WORDS maps a word to its toneless pinyin and, when one exists, a respelling made of characters with a single reading
of the same syllable and tone. For example, the first character of the Mandarin word for "reset" is replaced with
one pronounced only as chóng. Respelling applies only to the text sent to voices whose engine is known to misread
these words (params "respell": true); what the voice is logged as saying is unchanged.
"""

import re

WORDS = {
    "重置": ("chong zhi", "虫置"), "重新": ("chong xin", "虫新"), "重启": ("chong qi", "虫启"), "重复": ("chong fu", "虫复"),
    "重试": ("chong shi", "虫试"), "重命名": ("chong ming ming", "虫命名"), "重做": ("chong zuo", "虫做"), "重要": ("zhong yao", "众要"),
    "第一行": ("di yi hang", "第一航"), "第二行": ("di er hang", "第二航"), "第三行": ("di san hang", "第三航"), "第四行": ("di si hang", "第四航"),
    "第五行": ("di wu hang", "第五航"), "这一行": ("zhe yi hang", "这一航"), "两行": ("liang hang", "两航"), "每行": ("mei hang", "每航"),
    "整行": ("zheng hang", "整航"), "多行": ("duo hang", "多航"), "上一行": ("shang yi hang", "上一航"), "下一行": ("xia yi hang", "下一航"),
    "行数": ("hang shu", "航数"),
    "行高": ("hang gao", "航高"), "换行": ("huan hang", "换航"), "行号": ("hang hao", "航号"), "银行": ("yin hang", "银航"),
    "执行": ("zhi xing", "执形"), "运行": ("yun xing", "运形"), "不行": ("bu xing", "不形"),
    "长按": ("chang an", "常按"), "长度": ("chang du", "常度"), "增长": ("zeng zhang", "增掌"),
    "调整": ("tiao zheng", "条整"), "调大": ("tiao da", "条大"), "调小": ("tiao xiao", "条小"), "调高": ("tiao gao", "条高"),
    "调低": ("tiao di", "条低"), "调亮": ("tiao liang", "条亮"), "调用": ("diao yong", "掉用"), "音调": ("yin diao", "音掉"),
    "还原": ("huan yuan", "环原"), "还有": ("hai you", "孩有"), "上传": ("shang chuan", "上船"), "数据": ("shu ju", "树据"),
    "收藏": ("shou cang", None), "隐藏": ("yin cang", None), "相册": ("xiang ce", "象册"), "相机": ("xiang ji", "象机"),
    "相同": ("xiang tong", "香同"), "转发": ("zhuan fa", None), "旋转": ("xuan zhuan", "旋赚"), "右上角": ("you shang jiao", "右上脚"),
    "左上角": ("zuo shang jiao", "左上脚"), "角色": ("jue se", "决色"), "降序": ("jiang xu", "酱序"), "倒序": ("dao xu", "到序"),
    "处理": ("chu li", "楚理"), "更新": ("geng xin", "耕新"), "间隔": ("jian ge", "剑隔"), "空格": ("kong ge", "控格"),
    "空白": ("kong bai", "控白"), "清空": ("qing kong", None), "音乐": ("yin yue", "音月"), "模板": ("mu ban", None),
    "模式": ("mo shi", None), "曲线": ("qu xian", "区线"), "歌曲": ("ge qu", "歌取"), "属性": ("shu xing", None),
    "设为": ("she wei", "设维"), "校准": ("jiao zhun", "叫准"), "应用": ("ying yong", "硬用"), "响应": ("xiang ying", "响硬"),
    "加载": ("jia zai", "加再"), "下载": ("xia zai", "下再"), "只显示": ("zhi xian shi", "纸显示"), "选中": ("xuan zhong", "选众"),
    "卡住": ("qia zhu", None), "卡片": ("ka pian", None), "弹出": ("tan chu", "谈出"), "弹窗": ("tan chuang", "谈窗"),
    "分辨率": ("fen bian lv", "分辨律"), "名称": ("ming cheng", "名撑"), "对称": ("dui chen", "对趁"), "选择": ("xuan ze", None),
    "便宜": ("pian yi", "骈宜"), "差不多": ("cha bu duo", "岔不多"), "折叠": ("zhe die", "哲叠"), "缩小": ("suo xiao", "梭小"),
    "着急": ("zhao ji", None), "了解": ("liao jie", None), "得到": ("de dao", None), "参数": ("can shu", None),
}

_PATTERN = re.compile("|".join(sorted(map(re.escape, WORDS), key=len, reverse=True)))


def find(text: str) -> list[str]:
    return _PATTERN.findall(text)


def respell(text: str) -> str:
    return _PATTERN.sub(lambda m: WORDS[m.group(0)][1] or m.group(0), text)

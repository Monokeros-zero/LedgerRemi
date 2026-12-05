import unicodedata

from .domain import Invalid


ICONS = {
    'tag': ('🏷️', '通用', '其他支出 未分类'),
    'food': ('🍽️', '餐饮', '餐饮 美食 餐厅 堂食 饭馆 聚餐'),
    'takeout': ('🥡', '外卖', '外卖 打包'),
    'groceries': ('🥬', '买菜', '买菜 食材 水果 超市 生鲜'),
    'coffee': ('☕', '咖啡', '咖啡 奶茶 饮品'),
    'transit': ('🚇', '公共交通', '交通 公共交通 地铁 公交'),
    'car': ('🚕', '打车', '打车 网约车 汽车 停车'),
    'fuel': ('⛽', '加油', '加油 充电 燃油'),
    'basket': ('🧺', '日用', '日用 生活用品 百货 杂货'),
    'home': ('🏠', '住房', '住房 房租 租房 按揭'),
    'furniture': ('🛋️', '家居', '家居 家装 家具 装修'),
    'utilities': ('💡', '水电', '水电物业 水费 电费 燃气 物业'),
    'health': ('🩺', '医疗', '医疗 看诊 体检 医院 牙科'),
    'medicine': ('💊', '药品', '药品 药店 药物'),
    'signal': ('📶', '通讯', '通讯 话费 宽带 流量 网络'),
    'books': ('📚', '文教', '文教 图书 课程 教育 学习'),
    'game': ('🎮', '娱乐', '娱乐 游戏 电竞'),
    'film': ('🎬', '影音', '影音 电影 演出 视频 音乐'),
    'clothes': ('👕', '服饰', '服饰 衣物 衣服 服装'),
    'bag': ('👜', '鞋包', '鞋包 箱包'),
    'friends': ('👥', '社交', '社交 聚会 人情'),
    'gift': ('🎁', '礼物', '礼物 礼品 红包'),
    'subscription': ('🎟️', '订阅', '订阅 会员 软件'),
    'computer': ('💻', '数码', '数码 电脑 配件 电子'),
    'phone': ('📱', '手机', '手机 平板'),
    'travel': ('🧳', '旅行', '旅行 旅游 出游'),
    'hotel': ('🏨', '住宿', '住宿 酒店 民宿'),
    'sights': ('🗺️', '景点', '景点 景区 门票'),
    'plane': ('✈️', '机票', '机票 航班 飞机'),
    'services': ('🧰', '服务', '服务 大额服务 维修 保洁'),
    'wine': ('🍷', '烟酒', '烟酒 烟酒茶 酒类'),
    'wallet': ('👛', '钱包', '工资 薪水 薪资 其他收入'),
    'award': ('🏅', '奖金', '奖金 津贴'),
    'receipt': ('🧾', '报销', '报销回款 报销 报账 退款'),
    'growth': ('📈', '投资', '投资收益 投资 利息 理财'),
    'fitness': ('🏃', '运动', '运动 健身 体育'),
    'pet': ('🐾', '宠物', '宠物 猫 狗'),
    'shopping': ('🛍️', '购物', '购物 商场'),
    'heart': ('💚', '必需', '基本 必需'),
    'sparkles': ('✨', '提升', '提升 改善'),
    'diamond': ('💎', '溢价', '溢价 奢侈'),
    'star': ('⭐', '重点', '重点 收藏'),
}
ALIASES = sorted(((alias, key) for key, (_, _, aliases) in ICONS.items() for alias in aliases.split()),
                 key=lambda item: len(item[0]), reverse=True)


def icon_catalog():
    return [{'id': key, 'glyph': glyph, 'label': label} for key, (glyph, label, _) in ICONS.items()]


def validate_icon(value):
    if not isinstance(value, str) or value not in ICONS:
        raise Invalid('请选择图标库中的图标')
    return value


def match_icon(name, fallback='tag'):
    name = ''.join(unicodedata.normalize('NFKC', name).casefold().split())
    return next((key for alias, key in ALIASES if alias in name), fallback)

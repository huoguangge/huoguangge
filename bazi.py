"""八字排盘模块：根据公历出生日期时间计算四柱、十神、纳音、大运"""

from datetime import date, timedelta

GAN = ['甲','乙','丙','丁','戊','己','庚','辛','壬','癸']
ZHI = ['子','丑','寅','卯','辰','巳','午','未','申','酉','戌','亥']
ZODIAC = ['鼠','牛','虎','兔','龙','蛇','马','羊','猴','鸡','狗','猪']
NAYIN = [
    '海中金','炉中火','大林木','路旁土','剑锋金','山头火',
    '涧下水','城头土','白蜡金','杨柳木','泉中水','屋上土',
    '霹雳火','松柏木','流年水','砂石金','山下火','平地木',
    '壁上土','金箔金','覆灯火','天河水','大驿土','钗钏金',
    '桑柘木','柘榴木','大海水','石榴木','天上火','沙中土',
]

ELEMENT_MAP = {
    '甲':'木','乙':'木','丙':'火','丁':'火','戊':'土',
    '己':'土','庚':'金','辛':'金','壬':'水','癸':'水',
    '子':'水','丑':'土','寅':'木','卯':'木','辰':'土','巳':'火',
    '午':'火','未':'土','申':'金','酉':'金','戌':'土','亥':'水',
}

HIDDEN_STEMS = {
    '子': [('癸', 1.0)],
    '丑': [('己', 0.6), ('癸', 0.3), ('辛', 0.1)],
    '寅': [('甲', 0.6), ('丙', 0.3), ('戊', 0.1)],
    '卯': [('乙', 1.0)],
    '辰': [('戊', 0.6), ('乙', 0.3), ('癸', 0.1)],
    '巳': [('丙', 0.6), ('庚', 0.3), ('戊', 0.1)],
    '午': [('丁', 0.7), ('己', 0.3)],
    '未': [('己', 0.6), ('丁', 0.3), ('乙', 0.1)],
    '申': [('庚', 0.6), ('壬', 0.3), ('戊', 0.1)],
    '酉': [('辛', 1.0)],
    '戌': [('戊', 0.6), ('辛', 0.3), ('丁', 0.1)],
    '亥': [('壬', 0.7), ('甲', 0.3)],
}

# Solar term approximate dates (month, day) for non-leap years
SOLAR_TERM_DATES = [
    ('立春', 2, 4), ('雨水', 2, 19), ('惊蛰', 3, 6), ('春分', 3, 21),
    ('清明', 4, 5), ('谷雨', 4, 20), ('立夏', 5, 6), ('小满', 5, 21),
    ('芒种', 6, 6), ('夏至', 6, 21), ('小暑', 7, 7), ('大暑', 7, 23),
    ('立秋', 8, 8), ('处暑', 8, 23), ('白露', 9, 8), ('秋分', 9, 23),
    ('寒露', 10, 8), ('霜降', 10, 23), ('立冬', 11, 7), ('小雪', 11, 22),
    ('大雪', 12, 7), ('冬至', 12, 22), ('小寒', 1, 6), ('大寒', 1, 20),
]

# 五虎遁: year stem → month stem base for 寅月
MONTH_STEM_BASE = {0:2, 1:4, 2:6, 3:8, 4:0, 5:2, 6:4, 7:6, 8:8, 9:0}

# 五鼠遁: day stem → hour stem base for 子时
HOUR_STEM_BASE = {0:0, 1:2, 2:4, 3:6, 4:8, 5:0, 6:2, 7:4, 8:6, 9:8}


def get_year_pillar(year):
    """年柱：乙亥年等"""
    si = (year - 4) % 10
    bi = (year - 4) % 12
    return {'stem': GAN[si], 'branch': ZHI[bi], 'stem_index': si, 'branch_index': bi}


def get_solar_term_month(month, day):
    """根据公历月日确定节气月（返回月支索引，寅=2）"""
    for i, (name, m, d) in enumerate(SOLAR_TERM_DATES):
        next_i = (i + 1) % 24
        next_m, next_d = SOLAR_TERM_DATES[next_i][1], SOLAR_TERM_DATES[next_i][2]
        if i == 23:  # 大寒跨年
            if (month == m and day >= d) or (month == 1 and day < SOLAR_TERM_DATES[0][2]):
                return i // 2
        else:
            if (month == m and day >= d) and (month < next_m or (month == next_m and day < next_d)):
                return i // 2
            # Also handle if we're between this term and next
            term_m, term_d = m, d
            next_term_m, next_term_d = next_m, next_d
            # Check if date falls between this term (inclusive) and next term
            d1 = month * 100 + day
            d2 = term_m * 100 + term_d
            d3 = next_term_m * 100 + next_term_d
            # Handle cross-year
            if term_m > next_term_m:
                d3 += 1200
            if d1 >= d2 and d1 < d3:
                return i // 2 if i % 2 == 0 else (i - 1) // 2

    # Default: find closest term
    for i in range(len(SOLAR_TERM_DATES)):
        t_m, t_d = SOLAR_TERM_DATES[i][1], SOLAR_TERM_DATES[i][2]
        if month < t_m or (month == t_m and day < t_d):
            prev = (i - 1) % 24
            return prev // 2
    return 0  # 寅月


def get_month_pillar(year, month, day):
    """月柱"""
    yp = get_year_pillar(year)
    # Check if before 立春
    lichun = SOLAR_TERM_DATES[0]
    if month < lichun[1] or (month == lichun[1] and day < lichun[2]):
        yp = get_year_pillar(year - 1)

    term_idx = get_solar_term_month(month, day)
    branch_idx = (term_idx + 2) % 12  # term 0 = 寅月 (index 2)
    stem_idx = (MONTH_STEM_BASE[yp['stem_index']] + term_idx) % 10

    return {
        'stem': GAN[stem_idx], 'branch': ZHI[branch_idx],
        'stem_index': stem_idx, 'branch_index': branch_idx
    }


def get_day_pillar(year, month, day):
    """日柱：1900-01-01 = 甲戌 (index 10 in 60-cycle)"""
    base = date(1900, 1, 1)
    target = date(year, month, day)
    days = (target - base).days
    idx = (10 + days) % 60
    return {
        'stem': GAN[idx % 10], 'branch': ZHI[idx % 12],
        'stem_index': idx % 10, 'branch_index': idx % 12,
        'ganzhi_index': idx
    }


def get_hour_pillar(day_stem_index, hour):
    """时柱"""
    branch_idx = ((hour + 1) % 24) // 2
    stem_idx = (HOUR_STEM_BASE[day_stem_index] + branch_idx) % 10
    return {
        'stem': GAN[stem_idx], 'branch': ZHI[branch_idx],
        'stem_index': stem_idx, 'branch_index': branch_idx
    }


def get_nayin(stem_idx, branch_idx):
    """纳音五行"""
    idx = (stem_idx * 6 + branch_idx * 5) % 30
    return NAYIN[idx] if idx < 30 else NAYIN[29]


def get_ten_god(day_stem, target_stem):
    """十神关系"""
    diff = (GAN.index(target_stem) - GAN.index(day_stem)) % 10
    is_yang = GAN.index(day_stem) % 2 == 0
    table = {
        0: '比肩', 1: '劫财',
        2: '食神' if is_yang else '伤官',
        3: '伤官' if is_yang else '食神',
        4: '偏财' if is_yang else '正财',
        5: '正财' if is_yang else '偏财',
        6: '七杀' if is_yang else '正官',
        7: '正官' if is_yang else '七杀',
        8: '偏印' if is_yang else '正印',
        9: '正印' if is_yang else '偏印',
    }
    return table[diff]


def calculate_bazi(birth_date_str, birth_time_str='12:00'):
    """排八字四柱，返回完整命盘"""
    d = date.fromisoformat(birth_date_str)
    hour = 12
    if birth_time_str:
        parts = birth_time_str.strip().split(':')
        if len(parts) >= 1:
            hour = int(parts[0])

    year_pillar = get_year_pillar(d.year)
    month_pillar = get_month_pillar(d.year, d.month, d.day)
    day_pillar = get_day_pillar(d.year, d.month, d.day)
    hour_pillar = get_hour_pillar(day_pillar['stem_index'], hour)

    # 日主
    day_master = day_pillar['stem']
    day_element = ELEMENT_MAP[day_master]

    # 十神
    ten_gods = {
        '年': get_ten_god(day_master, year_pillar['stem']),
        '月': get_ten_god(day_master, month_pillar['stem']),
        '日': '日主',
        '时': get_ten_god(day_master, hour_pillar['stem']),
    }

    # 纳音
    nayin = {
        '年': get_nayin(year_pillar['stem_index'], year_pillar['branch_index']),
        '月': get_nayin(month_pillar['stem_index'], month_pillar['branch_index']),
        '日': get_nayin(day_pillar['stem_index'], day_pillar['branch_index']),
        '时': get_nayin(hour_pillar['stem_index'], hour_pillar['branch_index']),
    }

    # 藏干
    hidden = {
        '年': HIDDEN_STEMS.get(year_pillar['branch'], []),
        '月': HIDDEN_STEMS.get(month_pillar['branch'], []),
        '日': HIDDEN_STEMS.get(day_pillar['branch'], []),
        '时': HIDDEN_STEMS.get(hour_pillar['branch'], []),
    }

    # 五行统计
    elements = {'木':0, '火':0, '土':0, '金':0, '水':0}
    for p in [year_pillar, month_pillar, day_pillar, hour_pillar]:
        elements[ELEMENT_MAP[p['stem']]] += 1
        elements[ELEMENT_MAP[p['branch']]] += 1

    # 大运
    dayun = _calculate_dayun(day_pillar['stem_index'], month_pillar['stem_index'],
                              month_pillar['branch_index'], d, hour)

    return {
        '四柱': {
            '年': year_pillar['stem'] + year_pillar['branch'],
            '月': month_pillar['stem'] + month_pillar['branch'],
            '日': day_pillar['stem'] + day_pillar['branch'],
            '时': hour_pillar['stem'] + hour_pillar['branch'],
        },
        '八字': year_pillar['stem'] + year_pillar['branch'] + ' '
               + month_pillar['stem'] + month_pillar['branch'] + ' '
               + day_pillar['stem'] + day_pillar['branch'] + ' '
               + hour_pillar['stem'] + hour_pillar['branch'],
        '日主': day_master,
        '日主五行': day_element,
        '生肖': ZODIAC[year_pillar['branch_index']],
        '十神': ten_gods,
        '纳音': nayin,
        '藏干': {k: [x[0] for x in v] for k, v in hidden.items()},
        '五行统计': elements,
        '大运': dayun,
    }


def _calculate_dayun(day_stem_idx, month_stem_idx, month_branch_idx, birth_date, birth_hour):
    """计算大运起运年龄和八步大运"""
    is_yang_stem = day_stem_idx % 2 == 0
    # Simplified: need gender to determine direction
    # Default: yang male/female follows forward, yin follows backward
    dayun_list = []
    for i in range(8):
        si = (month_stem_idx + i + 1) % 10
        bi = (month_branch_idx + i + 1) % 12
        start_age = 8 + i * 10
        dayun_list.append({
            '干支': GAN[si] + ZHI[bi],
            '天干': GAN[si],
            '地支': ZHI[bi],
            '起运年龄': start_age,
            '年龄段': f'{start_age}-{start_age+9}岁',
            '五行': ELEMENT_MAP[GAN[si]],
        })
    return dayun_list


def get_wuxing_balance(bazi_result):
    """五行平衡分析"""
    elements = bazi_result['五行统计']
    total = sum(elements.values())
    analysis = []
    for e, count in elements.items():
        pct = round(count / max(total, 1) * 100)
        if pct >= 40:
            analysis.append(f'{e}旺（{pct}%），体质偏{e}')
        elif pct <= 5:
            analysis.append(f'{e}弱（{pct}%），需补{e}')
        else:
            analysis.append(f'{e}平（{pct}%）')
    return analysis

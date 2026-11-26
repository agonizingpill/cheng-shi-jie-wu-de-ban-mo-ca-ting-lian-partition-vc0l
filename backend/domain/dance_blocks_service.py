from core.records import get, need, scan, update
from domain.studio_panels_model import studio_panels
from domain.floor_readings_model import floor_readings
from domain.optics_surveys_model import optics_surveys
from domain.practice_holds_model import practice_holds
from domain.dance_blocks_model import dance_blocks
from domain import rescheduling


def _snapshot(conn, shift):
    return {
        'shift': shift,
        'panels': scan(conn, studio_panels),
        'readings': scan(conn, floor_readings),
        'scans': scan(conn, optics_surveys),
        'holds': [row for row in scan(conn, practice_holds) if row['shift'] == shift],
        'classes': [row for row in scan(conn, dance_blocks) if row['shift'] == shift],
    }


def plan_moves(conn, user, data):
    """只读预排：不写库、不占位，可反复重算。"""
    return rescheduling.build_plan(_snapshot(conn, data.shift))


def apply_moves(conn, user, data):
    """核对方案凭证后，把方案内的课程一次性切换到新分区。"""
    # 先按固定顺序锁住分区、签认与本班次课程/围挡，再重算比对凭证：
    # 确认途中底账有变就退回重算，不会带旧方案继续切换。
    # 踏点读数一经录入不再改写，只追加，故无需逐行锁定。
    for row in scan(conn, studio_panels):
        get(conn, studio_panels, row['code'], lock=True)
    for row in scan(conn, optics_surveys):
        get(conn, optics_surveys, row['code'], lock=True)
    for row in scan(conn, dance_blocks):
        if row['shift'] == data.shift:
            get(conn, dance_blocks, row['code'], lock=True)
    for row in scan(conn, practice_holds):
        if row['shift'] == data.shift:
            get(conn, practice_holds, row['code'], lock=True)
    current = rescheduling.build_plan(_snapshot(conn, data.shift))
    need(current['token'] == data.token, '方案已过期，围挡、余位或签认有变，请重新推算')
    need(current['moves'], current['message'] or '当前没有可执行的改派')
    for row in current['moves']:
        course = get(conn, dance_blocks, row['code'], lock=True)
        need(course['state'] != '已开课' and course['live_panel'] == row['from_panel'],
             '课程状态已改变，请重新推算')
    for row in current['moves']:
        update(conn, dance_blocks, row['code'], live_panel=row['to_panel'],
               move_note=f"同班次围挡合并改派，{row['from_panel']} → {row['to_panel']}",
               state='已调区')
    return {'shift': data.shift, 'token': current['token'], 'moved': current['moves'],
            'saved': current['saved'], 'feel_cost': current['feel_cost'],
            'message': current['message']}


def move_class(conn, user, data):
    from domain.floorplan import blocked
    course = get(conn,dance_blocks,data.course)
    codes = sorted(set((course['live_panel'],data.to_panel)))
    panels = {code:get(conn,studio_panels,code,lock=True) for code in codes}
    current = get(conn,dance_blocks,data.course,lock=True)
    need(course['live_panel']==current['live_panel'],'课程分区已变更，请刷新')
    source,target = panels[current['live_panel']],panels[data.to_panel]
    need(current['state']!='已开课' and source['code']!=target['code'],'该课不可改至当前分区')
    need(source['room']==target['room'],'仅可在当前舞室内改派')
    need(blocked(conn,practice_holds,source['code'],current['shift']),'当前区域未停练，保留原排课')
    need(not blocked(conn,practice_holds,target['code'],current['shift']),'目标分区也受围挡限制')
    used = sum(row['headcount'] for row in scan(conn,dance_blocks) if row['code']!=current['code']
        and row['live_panel']==target['code'] and row['shift']==current['shift'])
    need(used+current['headcount']<=target['people'],'目标分区当班人数超额')
    return update(conn,dance_blocks,data.course,live_panel=target['code'],move_note=data.reason,state='已调区')


def open_class(conn, user, data):
    from domain.floorplan import blocked
    course = get(conn,dance_blocks,data.course)
    panel = get(conn,studio_panels,course['live_panel'],lock=True)
    current = get(conn,dance_blocks,data.course,lock=True)
    need(course['live_panel']==current['live_panel'] and current['state']!='已开课','课程状态已改变')
    need(not blocked(conn,practice_holds,panel['code'],current['shift']),'该课程当前分区停练，请先调区')
    return update(conn,dance_blocks,data.course,state='已开课')

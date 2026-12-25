"""Production editor checks for browser_check.py. Use exported JSON as the model oracle."""

import json
import re
from playwright.sync_api import expect


def check_editor(page):
    press = page.keyboard.press
    view = page.get_by_label('谱面视图')
    palette = page.locator('.palette')
    pitches = page.locator('.statusbar .pitches')
    dialog = page.locator('dialog')
    tabs = page.locator('.track-name')
    toast = page.locator('.toast')

    def button(label):
        return page.get_by_role('button', name=label, exact=True)

    def field(name):
        return dialog.locator(f'[name="{name}"]')

    def submit(title, label='应用'):
        expect(dialog.locator('h2')).to_have_text(title)
        button(label).click()
        expect(dialog).to_have_count(0)

    def project():
        with page.expect_download() as download:
            press('Control+s')
        assert download.value.suggested_filename.endswith('.json')
        return json.loads(download.value.path().read_bytes())

    def beats(score, index=0, bar=0):
        return score['tracks'][index]['measures'][bar]['beats']

    def toggle(name, enabled=True):
        control = palette.get_by_role('button', name=name, exact=True)
        control.click()
        expect(control).to_have_attribute('aria-pressed', 'true' if enabled else 'false')

    def add(preset):
        page.get_by_title('新增乐器音轨').click()
        field('preset').select_option(preset)
        submit('新增音轨', '添加音轨')

    # Start from a new score so these checks do not depend on demo note content.
    button('文件').click()
    button('新建曲谱').click()
    field('title').fill('中文编辑测试')
    field('artist').fill('测试乐队')
    field('bars').fill('2')
    field('key').select_option('BMajorFlat')
    field('tempo').fill('100')
    submit('新建曲谱', '创建曲谱')
    expect(page.get_by_label('曲名', exact=True)).to_have_value('中文编辑测试')
    expect(page.get_by_label('作者 / 乐队')).to_have_value('测试乐队')
    expect(page.get_by_label('当前小节速度')).to_have_value('100')
    expect(tabs).to_have_count(1)
    press('Shift+Slash')
    expect(dialog.locator('h2')).to_have_text('快捷键一览')
    expect(dialog).to_contain_text('删除音符 / 删除节拍')
    expect(dialog).to_contain_text('五线谱输入时')
    press('Escape')
    expect(dialog).to_have_count(0)
    for state in ('true', 'false', 'true'):
        press('Control+1')
        expect(button('工具栏')).to_have_attribute('aria-pressed', state)

    view.select_option('tab')
    button('揉弦').click()
    expect(toast).to_have_text('请先选中音符再应用技巧')
    # Re-select the same cell to delimit independent single-digit fret edits.
    for fret, name in enumerate('G2 A♭2 A2 B♭2 B2 C3 C♯3 D3 E♭3 E3'.split()):
        press('Home')
        press(str(fret))
        expect(pitches).to_have_text(name)
    press('Home')
    press('1')
    press('2')
    expect(pitches).to_have_text('G3')
    press('Control+z')
    expect(pitches).to_have_text('E3')
    press('Control+y')
    expect(pitches).to_have_text('G3')
    button('延音').click()
    expect(toast).to_have_text('添加延音线需要上一拍有同弦、同音高的音符')
    expect(button('延音')).to_have_attribute('aria-pressed', 'false')
    toggle('1/8')
    press('Shift+Enter')
    expect(page.locator('.sheet-info')).to_contain_text('共 3 小节')
    press('Control+z')
    toggle('1/16')
    press('Enter')
    expect(page.locator('.score-beat')).to_have_count(9)
    press('Control+z')
    toggle('附点')
    toggle('双附点')
    expect(button('附点')).to_have_attribute('aria-pressed', 'false')
    toggle('附点')
    toggle('三连音')
    toggle('休止')
    expect(pitches).to_have_text('休止')
    press('Control+z')
    expect(pitches).to_have_text('G3')

    # Delete removes a note, Shift+Delete removes the entire beat.
    press('Enter')
    expect(page.locator('.score-beat')).to_have_count(9)
    press('5')
    expect(pitches).to_have_text('C3')
    press('Delete')
    expect(pitches).to_have_text('休止')
    expect(page.locator('.score-beat')).to_have_count(9)
    press('Shift+Delete')
    expect(page.locator('.score-beat')).to_have_count(8)
    press('Shift+Enter')
    expect(page.locator('.sheet-info')).to_contain_text('共 3 小节')
    button('删除小节').click()
    expect(page.locator('.sheet-info')).to_contain_text('共 2 小节')
    press('Home')
    press('Control+c')
    press('ArrowRight')
    press('Control+v')
    a, b = beats(project())[:2]
    assert a['id'] != b['id'] and a['notes'] == b['notes']
    assert b['notes'][0]['fret'] == 12 and a['duration'] == b['duration']
    duration = b['duration']
    assert duration['value'] == 16 and duration['dotted'] and not duration['doubleDotted']
    assert duration['tuplet'] == {'enters': 3, 'times': 2}
    for label, kind in [('延音', 'tie'), ('闷X', 'dead'), ('鬼音', 'ghost')]:
        toggle(label)
        assert beats(project())[1]['notes'][0]['type'] == kind
        toggle(label, False)
    for label in ('H/P', '滑音', '推弦', '揉弦', 'P.M.', 'N.H.', '重音', '强音', '跳音', '拍弦', '勾弦', '留音'):
        toggle(label)
    b = beats(project())[1]
    fx = b['notes'][0]['effect']
    assert all(fx[k] for k in ('hammer', 'vibrato', 'palmMute', 'accent', 'heavyAccent', 'staccato', 'letRing'))
    assert fx['slide'] == 'shift' and fx['harmonic'] == 'natural' and fx['bend']['semitones'] == 2
    assert b['effect']['slap'] and b['effect']['pop']
    print('PASS  TAB 0–9/12, undo/redo, clipboard, note/beat/bar edits, 4 modifiers, 15 techniques', flush=True)

    press('e')
    for key, value in [('chord', 'C7'), ('lyrics', '词'), ('text', '轻弹'), ('velocity', '87'),
                       ('bend', '1.5'), ('tempo', '108')]:
        field(key).fill(value)
    field('bendType').select_option('prebend')
    field('slide').select_option('legato')
    field('harmonic').select_option('pinch')
    submit('节拍详情')
    b = beats(project())[1]
    assert (b['chord'], b['lyrics'], b['text'], b['tempo']) == ('C7', '词', '轻弹', 108)
    n = b['notes'][0]
    fx = n['effect']
    assert n['velocity'] == 87 and fx['bend'] == {'type': 'prebend', 'semitones': 1.5}
    assert fx['slide'] == 'legato' and fx['harmonic'] == 'pinch'
    expect(page.locator('.score-beat').nth(1)).to_have_accessible_name(
        re.compile('C7 · 轻弹 · 词'))

    press('ArrowRight')
    view.select_option('jianpu')
    for degree, name in enumerate('B♭2 C3 D3 E♭3 F3 G3 A3'.split(), 1):
        press(str(degree))
        expect(pitches).to_have_text(name)
    for key, name in [('1', 'B♭2'), ('Shift+Digit3', 'B2'), ('b', 'B♭2'), ('Shift+Equal', 'B♭3'),
                      ('-', 'B♭2'), ('0', '休止')]:
        press(key)
        expect(pitches).to_have_text(name)
    press('Control+z')
    expect(pitches).to_have_text('B♭2')
    button('音轨设置').click()
    field('name').fill('测试贝斯')
    field('tuning').fill('200, 38, 33, 28')
    button('应用').click()
    expect(dialog.get_by_role('alert')).to_have_text('请输入 1–8 个 0–127 范围内的 MIDI 音高')
    field('tuning').fill('41, 36, 31, 26')
    field('capo').fill('1')
    with page.expect_response('**/api/score/refinger') as refinger:
        submit('音轨设置')
    assert refinger.value.ok
    expect(page.locator('.part')).to_contain_text('测试贝斯')
    expect(page.locator('.part')).to_contain_text('变调夹 1 品')
    with page.expect_response('**/api/score/refinger'):
        button('自动指法').click()
    expect(toast).to_have_text('已重新计算最优指法')
    score = project()
    bass = score['tracks'][0]
    assert bass['tuning'] == [41, 36, 31, 26] and bass['capo'] == 1
    notes = [b['notes'][0] for b in beats(score)[:3]]
    assert [n['midi'] for n in notes] == [55, 55, 46]
    assert all(bass['tuning'][n['string']-1] + 1 + n['fret'] == n['midi'] for n in notes)

    press('Home')
    add('piano')
    expect(tabs).to_have_count(2)
    view.select_option('staff')
    page.locator('.score-beat').first.dblclick()
    expect(pitches).not_to_have_text('休止')
    press('Control+z')
    expect(pitches).to_have_text('休止')
    for key, name in zip('abcdefg', 'A4 B♭4 C4 D4 E♭4 F4 G4'.split()):
        press(key)
        expect(pitches).to_have_text(name)
    press('Control+c')
    add('drums')
    press('Control+v')
    expect(toast).to_have_text('打击乐音轨与旋律音轨之间不能互相粘贴节拍')
    expect(pitches).to_have_text('休止')
    press('Control+z')
    expect(tabs).to_have_count(2)
    # The piano's lowest note cannot fit on this bass. Reject the paste
    # without erasing the selected bass note or recording an empty undo step.
    button('键盘').click()
    page.locator('.piano button[data-midi="21"]').click()
    expect(pitches).to_have_text('A0')
    press('Control+c')
    tabs.first.click()
    press('Control+v')
    expect(toast).to_have_text('目标音轨的调弦无法容纳这一拍的音符')
    expect(pitches).to_have_text('G3')
    press('Control+z')
    expect(pitches).to_have_text('G4')
    button('键盘').click()

    press('End')
    press('r')
    field('meter').select_option('6/8')
    field('key').select_option('GMajor')
    field('marker').fill('副歌')
    field('tempo').fill('86')
    field('open').check()
    field('repeat').select_option('3')
    field('pass0').check()
    field('pass2').check()
    submit('小节设置')
    expect(page.locator('.bar-control')).to_contain_text('6/8')
    expect(page.get_by_label('当前小节速度')).to_have_value('86')
    before = project()
    bar = before['measures'][1]
    assert bar['timeSignature'] == {'num': 6, 'den': 8} and bar['keySignature'] == 'GMajor'
    assert bar['marker']['title'] == '副歌' and bar['tempo'] == 86
    assert bar['repeatOpen'] and bar['repeatClose'] == 3 and bar['repeatAlternative'] == 5
    assert all(len(beats(before, i, 1)) == 6 for i in (0, 1))
    press('Home')
    for all_tracks in (False, True):
        button('移调').click()
        field('semitones').fill('2')
        field('all').set_checked(all_tracks)
        submit('移调')
        after = project()
        for i in (0, 1):
            original = [n['midi'] for b in beats(before, i) for n in b['notes']]
            actual = [n['midi'] for b in beats(after, i) for n in b['notes']]
            assert original and actual == [m + (2 if all_tracks or i else 0) for m in original]
        assert after['meta']['keySignature'] == ('CMajor' if all_tracks else 'BMajorFlat')
        assert after['measures'][1]['keySignature'] == ('AMajor' if all_tracks else 'GMajor')
        assert beats(after)[1]['chord'] == ('D7' if all_tracks else 'C7')
        press('Control+z')
    print('PASS  staff double-click/A–G, Jianpu 1–7/0/#/b/+/- and 7 dialogs incl. retuning and transpose', flush=True)

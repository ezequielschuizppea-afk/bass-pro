"""Chinese production-UI coverage for exports and the two import studios."""
from pathlib import Path
import json
import re
import xml.etree.ElementTree as ET

import fitz
from playwright.sync_api import expect

from backend.gtp_io import read_gtp
from backend.jianpu import parse_jianpu_text


REFERENCE = Path.home() / 'Desktop' / 'pdf-tab-to-gp5' / '痛仰乐队-《西湖》-贝斯.pdf'


def download(page, button, ext):
    with page.expect_download(timeout=30000) as event:
        button.click()
    file = event.value
    assert file.suggested_filename.endswith('.' + ext), file.suggested_filename
    assert not file.failure()
    data = file.path().read_bytes()
    assert data, file.suggested_filename
    return data


def pitches(score):
    return [[[sorted(n['midi'] for n in beat['notes']) for beat in bar['beats']]
             for bar in track['measures']] for track in score['tracks']]


def check_downloads(page):
    button = lambda name: page.get_by_role('button', name=name, exact=True)
    title = page.get_by_label('曲名', exact=True)
    original = title.input_value()
    files = {}
    for ext in ('gp5', 'gp4', 'gp3', 'mid', 'musicxml', 'txt', 'json'):
        button('导出').click()
        item = page.locator('.menu.export button').filter(has_text=re.compile(r'\.' + ext + '$'))
        files[ext] = download(page, item, ext)
    score = json.loads(files['json'])
    assert score['meta']['title'] == original
    assert (len(score['tracks']), len(score['measures'])) == (3, 4)
    for ext in ('gp5', 'gp4', 'gp3'):
        parsed = read_gtp(files[ext], filename='test.' + ext)
        assert pitches(parsed) == pitches(score), ext
    assert files['mid'].startswith(b'MThd') and b'MTrk' in files['mid']
    musicxml = ET.fromstring(files['musicxml'])
    assert musicxml.tag == 'score-partwise' and len(musicxml.findall('part')) == 3
    assert all(len(part.findall('measure')) == 4 for part in musicxml.findall('part'))
    text = files['txt'].decode('utf-8')
    assert original in text and '1=G' in text
    assert pitches(parse_jianpu_text(text))[0] == pitches(score)[0]

    for ext in ('gp5', 'json'):
        # Change the title to make sure the editor really displays the reopened file.
        title.fill('待替换')
        with page.expect_file_chooser() as chooser:
            button('打开').click()
        with page.expect_response('**/api/score/open') as opened:
            chooser.value.set_files(dict(name='回读.' + ext, mimeType='application/octet-stream',
                                         buffer=files[ext]))
        restored = opened.value.json()
        assert pitches(restored) == pitches(score)
        if ext == 'json':
            assert restored == score
        expect(title).to_have_value(original)
        expect(page.locator('.track-name')).to_have_count(3)
        expect(page.locator('.sheet-info')).to_contain_text('共 4 小节')
        expect(page.locator('.score-sheet .score-svg').first).to_be_visible()
    print('PASS  downloads (bytes)', {k: len(v) for k, v in files.items()},
          'GP5 + JSON reopened in editor', flush=True)


def check_jianpu(page, capture):
    button = lambda name: page.get_by_role('button', name=name, exact=True)
    button('简谱工坊').click()
    dialog = page.get_by_role('dialog', name='简谱工坊')
    expect(button('简谱转曲谱')).to_have_attribute('aria-pressed', 'true')
    svg = dialog.locator('.score-svg').first
    expect(svg).to_be_visible()
    dialog.get_by_label('载入示例').select_option('1')
    text = dialog.get_by_label('简谱输入')
    expect(text).to_have_value(re.compile('欢乐颂'))
    expect(dialog.locator('.preview-pane')).to_contain_text('共 16 小节 · 116 BPM')
    expect(svg).to_be_visible()
    # A single triad plus accidental and octave drills; check actual pitches.
    custom = "# 和弦与音程练习\n1=C  4/4  ♩=100\n| (1 3 5) {词} #4 b7 1' | 5, - - - |"
    dialog.get_by_label('目标乐器').select_option('guitar_6_std')
    expect(dialog.locator('.notation-input option:checked').first).to_contain_text('六弦吉他')
    with page.expect_response(lambda r: r.url.endswith('/api/jianpu/to-score')
                              and r.request.post_data_json['text'] == custom) as event:
        text.fill(custom)
    score = event.value.json()
    assert score['tracks'][0]['measures'][0]['beats'][0]['lyrics'] == '词'
    assert pitches(score) == [[[[48, 52, 55], [54], [58], [60]], [[43]]]]
    expect(dialog.locator('.preview-pane')).to_contain_text('共 2 小节 · 100 BPM')
    expect(svg).to_be_visible()
    expect(svg).to_contain_text('词')
    for layer in ('五线谱', 'TAB', '简谱'):
        expect(dialog.locator(f'.score-svg [aria-label="{layer}"]').first).to_be_visible()
    expect(dialog.locator('.warning, .error')).to_have_count(0)
    text.blur()
    capture('04-jianpu-studio-zh')
    raw = download(page, button('导出 .gp5'), 'gp5')
    assert pitches(read_gtp(raw, filename='test.gp5')) == pitches(score)
    button('在编辑器中打开').click()
    expect(dialog).to_have_count(0)
    expect(page.get_by_label('曲名', exact=True)).to_have_value('和弦与音程练习')
    expect(page.locator('.sheet-info')).to_contain_text('共 2 小节')
    expect(page.locator('.score-sheet .score-svg').first).to_contain_text('词')

    button('简谱工坊').click()
    button('当前音轨转简谱').click()
    key = dialog.get_by_label('目标调号')
    output = dialog.get_by_label('简谱输出')
    for letter, chord in [('C', '(1 3 5)'), ('G', '(4v 6v 1)'), ('D', '(#6v 2 4)')]:
        key.select_option(letter + 'Major')
        expect(output).to_have_value(re.compile('1=' + letter + r'\s'))
        result = output.input_value()
        assert chord + ' {词}' in result
        assert pitches(parse_jianpu_text(result, preset_key='guitar_6_std')) == pitches(score)
    button('复制').click()
    expect(dialog.get_by_role('status')).to_have_text('已复制到剪贴板')
    assert page.evaluate('navigator.clipboard.readText()').replace('\r\n', '\n') == result
    assert download(page, button('下载 .txt'), 'txt').decode('utf-8') == result
    # Headless Edge can leave the native print dialog pending indefinitely.
    # Check the button dispatch, then actually print via Chromium's PDF API.
    page.evaluate("""() => {
        window.originalPrint = window.print
        window.print = () => { window.sawPrint = true }
    }""")
    try:
        button('打印').click()
        assert page.evaluate('window.sawPrint')
    finally:
        page.evaluate('() => { window.print = window.originalPrint; delete window.originalPrint }')
    with fitz.open(stream=page.pdf(), filetype='pdf') as printed:
        printed_text = ''.join(p.get_text() for p in printed)
        assert '1=D' in printed_text and '(#6v 2 4)' in printed_text, printed_text[:300]
        assert not any(label in printed_text for label in ('混音台', '简谱工坊', '节拍器', '下载'))
    page.keyboard.press('Escape')
    expect(dialog).to_have_count(0)
    print('PASS  Jianpu example, live SVG, lyrics, GP5, C/G/D relabeling, clipboard, TXT, print', flush=True)


def check_pdf(page, capture):
    button = lambda name: page.get_by_role('button', name=name, exact=True)
    button('导入 PDF').click()
    dialog = page.get_by_role('dialog', name='导入 PDF 转谱')
    expect(dialog).to_contain_text('拖入 PDF 或点击选择文件')
    img = dialog.locator('.pdf-image img')

    def preview(number, action):
        with page.expect_response(f'**/api/pdf/preview/*/{number-1}', timeout=30000) as event:
            action()
        response = event.value
        assert response.ok and response.headers['content-type'] == 'image/png'
        assert response.body().startswith(b'\x89PNG\r\n\x1a\n')
        expect(img).to_have_attribute('alt', f'原谱第 {number} 页')
        img.evaluate('image => image.decode()')
        assert img.evaluate('image => image.naturalWidth > 0 && image.naturalHeight > 0')
        expect(dialog.locator('.preview-pane .pane-header')).to_contain_text(f'{number} / 3')

    preview(1, lambda: dialog.locator('.drop-zone input').set_input_files(REFERENCE))
    expect(dialog.get_by_title('上一页')).to_be_disabled()
    width = img.bounding_box()['width']
    for label, zoom in [('放大', 125), ('缩小', 100), ('缩小', 75), ('放大', 100)]:
        dialog.get_by_title(label, exact=True).click()
        expect(dialog.locator('.preview-pane .pane-header')).to_contain_text(str(zoom) + '%')
        assert abs(img.bounding_box()['width'] - width * zoom / 100) < 1
    preview(2, dialog.get_by_title('下一页').click)
    preview(1, dialog.get_by_title('上一页').click)
    with page.expect_response('**/api/pdf/convert', timeout=30000) as first:
        button('转换并校验').click()
    report = first.value.json()['report']
    assert (report['bars'], report['notes'], report['tempo'], report['key']) == (85, 609, 86, 'FMajorSharp')
    assert report['verification']['mismatches'] == 0
    expect(dialog.locator('.pdf-review h3').first).to_contain_text('85 小节 · 609 音符')
    expect(dialog.locator('.verified')).to_contain_text('0 处不一致')
    rows = dialog.locator('.diagnostics tbody tr')
    expect(rows).to_have_count(85)
    expect(dialog.locator('.verified')).to_contain_text('616 个音符')
    expect(dialog.locator('.diagnostics .warning').first).to_contain_text('请对照原谱核对节奏')
    dialog.locator('.review-scroll').evaluate('el => el.scrollTop = 0')
    capture('05-pdf-import-zh')
    review = dialog.get_by_label('仅看需复核')
    review.check()
    expect(rows).to_have_count(0)
    review.uncheck()
    expect(rows).to_have_count(85)
    preview(3, rows.last.get_by_title('跳转到对应原谱页').click)
    expect(dialog.get_by_title('下一页')).to_be_disabled()
    button('预览曲谱').click()
    expect(dialog.locator('.score-svg').first).to_be_visible()
    button('返回诊断').click()
    dialog.get_by_label('速度 (BPM)').fill('88')
    expect(dialog.locator('.verified')).to_have_count(0)
    expect(button('转换并校验')).to_be_visible()
    with page.expect_response('**/api/pdf/convert', timeout=30000) as second:
        raw = download(page, button('导出 .gp5'), 'gp5')
    assert second.value.json()['report']['verification']['mismatches'] == 0
    parsed = read_gtp(raw, filename='test.gp5')
    assert parsed['meta']['tempo'] == 88 and len(parsed['measures']) == 85
    expect(dialog.locator('.verified')).to_contain_text('0 处不一致')
    with page.expect_response('**/api/pdf/session/*') as closed:
        button('在编辑器中打开').click()
    assert closed.value.status == 204
    expect(dialog).to_have_count(0)
    expect(page.get_by_label('曲名', exact=True)).to_have_value('西湖')
    expect(page.locator('.sheet-info')).to_contain_text('共 85 小节')
    expect(page.get_by_label('当前小节速度')).to_have_value('88')
    expect(page.get_by_label('跳转到段落标记')).to_contain_text('前奏1.1')
    expect(page.locator('.score-sheet .score-pages')).to_contain_text('前奏1.1')
    page.keyboard.press('End')
    expect(page.locator('.score-cursor')).to_have_attribute('data-measure', '84')
    expect(page.locator('.score-cursor')).to_be_in_viewport()
    print('PASS  PDF: 3 PNGs, 75–125%, 85 bars / 609 notes / 0 mismatches, 0 flagged, '
          '86→88 BPM, GP5, marker, final bar, session closed', flush=True)


def check_studios(page, capture):
    check_downloads(page)
    check_jianpu(page, capture)
    check_pdf(page, capture)

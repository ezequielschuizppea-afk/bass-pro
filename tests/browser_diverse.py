"""Opt-in Chinese UI checks against real read-only files, without playback.

Run after building the frontend: python tests/browser_diverse.py
Pass case names to run a subset, e.g. python tests/browser_diverse.py rose bach.
"""
import logging
import os
from pathlib import Path
import sys
import tempfile
import threading

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from browser_check import EDGE, ROOT, RUNTIME, app, button
from browser_studios import download, pitches
from backend.gtp_io import read_gtp

LOCAL = Path.home() / 'Desktop' / '贝斯谱'
WEB = RUNTIME / 'web_pdf_samples'
SHOTS = ROOT / 'verification' / 'diverse_qa'
PDFS = {
    'rose': (LOCAL / '玫瑰传说 - 副本.pdf', 'gp7'),
    'bach': (WEB / 'mutopia_cello_0_bwv1008-a4.pdf', 'staff'),
    'aguado': (WEB / 'mutopia_guitar_0_aguado-op03n01-a4.pdf', 'staff'),
    'aguado2': (WEB / 'mutopia_guitar_1_aguado-op03n02-a4.pdf', 'staff'),
    'vocalise': (WEB / 'mutopia_piano_0_Vocalise1-a4.pdf', 'staff'),
    'west5': (LOCAL / '西湖+痛仰.pdf', 'gp5'),
    'west7': (LOCAL / '西湖_改.pdf', 'gp7'),
}


def capture(page, case):
    page.mouse.move(1, 1)
    page.evaluate('() => document.fonts.ready')
    page.screenshot(path=SHOTS / f'{case}.png', animations='disabled')


def check_layers(container):
    svg = container.locator('.score-svg').first
    expect(svg).to_be_visible()
    for layer in ('五线谱', 'TAB', '简谱'):
        expect(svg.locator(f'g[aria-label="{layer}"]').first).to_be_visible()
    assert svg.evaluate("s => !!s.querySelector('path') && !/NaN|Infinity/.test(s.outerHTML)")


def check_editor(page, score):
    expect(page.get_by_label('曲名', exact=True)).to_have_value(score['meta']['title'])
    expect(page.locator('.sheet-info')).to_contain_text(f"共 {len(score['measures'])} 小节")
    expect(page.locator('.track-name')).to_have_count(len(score['tracks']))
    page.get_by_label('谱面视图').select_option('all')
    check_layers(page.locator('.score-sheet'))


def show_measure(dialog, number):
    """Scroll through the virtualized preview until the desired system is mounted."""
    panel = dialog.locator('.jianpu-preview')
    assert panel.evaluate(r"""async (panel, number) => {
        for (let i = 0; i < 30; i++) {
            const row = [...panel.querySelectorAll('.score-svg')].find(svg => {
                const m = svg.ariaLabel.match(/第 (\d+)–(\d+) 小节/)
                return m && +m[1] <= number && +m[2] >= number
            })
            if (row) {
                row.scrollIntoView({block: 'start'})
                return true
            }
            panel.scrollBy(0, panel.clientHeight * .85)
            await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
        }
        return false
    }""", number)


def check_pdf(page, case):
    pdf, dialect = PDFS[case]
    button(page, '导入 PDF').click()
    dialog = page.get_by_role('dialog', name='导入 PDF 转谱')
    with page.expect_response('**/api/pdf/preview/*/0') as preview, \
            page.expect_response('**/api/pdf/analyze') as analysis:
        dialog.locator('.drop-zone input').set_input_files(pdf)
    info = analysis.value.json()
    assert info.get('dialect') == dialect and info.get('notes', 0) > 0, info
    assert preview.value.headers['content-type'] == 'image/png'
    assert preview.value.body().startswith(b'\x89PNG\r\n\x1a\n')
    img = dialog.get_by_alt_text('原谱第 1 页')
    img.evaluate('i => i.decode()')
    assert img.evaluate('i => i.naturalWidth > 0 && i.naturalHeight > 0')
    expect(img).to_be_in_viewport()

    with page.expect_response('**/api/pdf/convert') as result:
        button(page, '转换并校验').click()
    payload = result.value.json()
    assert result.value.ok, payload
    report, score = payload['report'], payload['score']
    for key in ('dialect', 'bars', 'notes', 'tempo', 'key', 'tuning'):
        assert report[key] == info[key], (key, report[key], info[key])
    verify = report['verification']
    assert verify['mismatches'] == 0 and verify['notes'] > 0, verify
    expect(dialog.locator('.verified')).to_contain_text('0 处不一致')
    expect(dialog.locator('.pdf-review h3').first).to_contain_text(
        f"{report['bars']} 小节 · {report['notes']} 音符")
    if case == 'rose':
        # The matching GP includes the opening rest systems and later dense runs.
        assert (report['bars'], report['tempo'], report['tuning']) == (89, 80, [43, 38, 33, 26])
        meters = [m['timeSignature'] for m in score['measures']]
        assert [i+1 for i, m in enumerate(meters) if m == {'num': 1, 'den': 4}] == list(range(8, 21))
        assert meters[20] == {'num': 4, 'den': 4}
        assert meters[68:70] == [{'num': 2, 'den': 4}, {'num': 4, 'den': 4}]

    button(page, '预览曲谱').click()
    selector = dialog.get_by_label('预览音轨')
    for index in range(len(score['tracks'])):
        selector.select_option(str(index))
        check_layers(dialog)
    selector.select_option('0')
    expect(dialog.locator('.score-svg').first).to_be_in_viewport()
    assert img.bounding_box()['x'] + img.bounding_box()['width'] < dialog.locator('.score-svg').first.bounding_box()['x']
    if case == 'rose':
        # Preserve the tuning and tempo on the left and show the first
        # played notes on the right, after the long opening rests.
        show_measure(dialog, 21)
    if case in ('rose', 'bach', 'aguado'):
        capture(page, case)
    raw = download(page, button(page, '导出 .gp5'), 'gp5')
    assert pitches(read_gtp(raw, filename='converted.gp5')) == pitches(score)
    with page.expect_response('**/api/pdf/session/*') as closed:
        button(page, '在编辑器中打开').click()
    assert closed.value.status == 204
    expect(dialog).to_have_count(0)
    check_editor(page, score)
    print('PASS', case, 'PNG, GP5, editor', report['bars'], 'bars,', report['notes'],
          'printed,', verify['notes'], 'read back', flush=True)


def check_persona(page):
    with page.expect_file_chooser() as chooser:
        button(page, '打开').click()
    assert '.gpx' in chooser.value.element.get_attribute('accept').split(',')
    with page.expect_response('**/api/score/open') as opened:
        chooser.value.set_files(LOCAL / 'Persona 5 - Life Will Change.gpx')
    score = opened.value.json()
    assert opened.value.ok, score
    counts = [sum(len(b['notes']) for m in t['measures'] for b in m['beats']) for t in score['tracks']]
    assert (len(counts), len(score['measures']), sum(counts)) == (7, 145, 9196)
    check_editor(page, score)
    # Guitar I has notes from the first measure. The vocal enters later.
    page.locator('.track-name').get_by_text('Guitar I', exact=True).click()
    expect(page.locator('.part b')).to_have_text('Guitar I')
    page.keyboard.press('Home')
    expect(page.locator('.score-svg[data-system="0"]')).to_be_in_viewport()
    expect(page.locator('.score-beat:not([aria-label*="休止"])').first).to_be_visible()
    check_layers(page.locator('.score-sheet'))
    capture(page, 'persona')
    print('PASS Persona GPX, 145 bars, per-track notes', counts, flush=True)


def main():
    cases = sys.argv[1:] or ['rose', 'bach', 'aguado', 'persona']
    logging.getLogger('werkzeug').setLevel(logging.WARNING)
    SHOTS.mkdir(parents=True, exist_ok=True)
    server = make_server('127.0.0.1', 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with tempfile.TemporaryDirectory(dir=RUNTIME, ignore_cleanup_errors=True) as tmp:
            os.environ.update(TMP=tmp, TEMP=tmp, TMPDIR=tmp)
            with sync_playwright() as driver:
                browser = driver.chromium.launch(executable_path=str(EDGE) if EDGE.is_file() else None,
                    headless=True, downloads_path=tmp, args=['--mute-audio', '--disable-background-networking'])
                url = f'http://127.0.0.1:{server.server_port}/scores/edit'
                print('Browser', browser.version, url, flush=True)
                for case in cases:
                    errors = []
                    width, height = (1440, 1110) if case == 'persona' else (1220, 1024)
                    page = browser.new_page(locale='zh-CN', device_scale_factor=1.5,
                        viewport={'width': width, 'height': height})
                    page.set_default_timeout(30000)
                    page.on('pageerror', lambda e: errors.append(str(e)))
                    page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
                    page.on('response', lambda r: errors.append((r.status, r.url)) if r.status >= 400 else None)
                    try:
                        page.goto(url)
                        expect(page.locator('html')).to_have_attribute('lang', 'zh-CN')
                        expect(page.locator('.score-svg').first).to_be_visible()
                        if case == 'persona':
                            check_persona(page)
                        else:
                            check_pdf(page, case)
                        assert not errors, errors
                    except Exception:
                        page.screenshot(path=RUNTIME / 'diverse-failure.png')
                        raise
                    finally:
                        page.close()
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


if __name__ == '__main__':
    main()

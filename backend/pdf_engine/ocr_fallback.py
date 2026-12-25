"""Opt-in OCR for upright scans of numbered notation and printed TAB.

RapidOCR's recognition model is distributed with the package. Running it
directly with ONNX Runtime keeps OCR usable with a mismatched OpenCV/NumPy ABI.
Segment horizontal text lines by their ink projection. TAB uses a separate
rule detection and fret segmentation pass. No scanned staff pitches are
derived from ordinary text OCR.
"""
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path
import fitz


@lru_cache(maxsize=1)
def _recognizer():
    package = find_spec('rapidocr_onnxruntime')
    if not package or not package.origin:
        raise ValueError('OCR requires the rapidocr-onnxruntime recognition model.')
    import onnxruntime as ort
    root = Path(package.origin).parent/'models'
    model = next(root.glob('*_rec_infer.onnx'), None)
    if not model:
        raise ValueError('No RapidOCR recognition model found.')
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(model), options, providers=['CPUExecutionProvider'])
    alphabet = session.get_modelmeta().custom_metadata_map.get('character','').splitlines()
    if not alphabet:
        raise ValueError('RapidOCR recognition model lacks its character dictionary.')
    return session, [''] + alphabet + [' ']


def _read_line(crop, session, alphabet):
    import numpy as np
    from PIL import Image
    width = max(24, min(2304, round(48*crop.shape[1]/crop.shape[0])))
    im = Image.fromarray(crop).resize((width,48),Image.Resampling.BILINEAR)
    pixels = np.asarray(im, dtype=np.float32)/127.5-1
    inputs = np.zeros((1,3,48,max(320,width)), dtype=np.float32)
    inputs[0,:,:,:width] = pixels
    outputs = session.run(None,{session.get_inputs()[0].name:inputs})[0][0]
    chars, confidence = [], []
    previous = None
    for i,index in enumerate(outputs.argmax(axis=-1)):
        if 0 < index < len(alphabet) and index != previous:
            chars.append(alphabet[index])
            confidence.append(float(outputs[i,index]))
        previous = index
    return ''.join(chars).strip(), sum(confidence)/max(1,len(chars))


def _render(page):
    import numpy as np
    zoom = min(3., 2800/max(page.rect.width,page.rect.height))
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom),colorspace=fitz.csGRAY,alpha=False)
    pixels = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width)
    return pixels, zoom


def _text_lines(pixels, reader):
    import numpy as np
    height_px, width_px = pixels.shape
    ink = pixels < min(190., np.median(pixels)*.76)
    active = np.where(ink.sum(axis=1) > max(3,width_px*.002))[0]
    if not len(active):
        return
    bands = np.split(active, np.where(np.diff(active)>max(3,height_px*.002))[0]+1)
    for band in bands:
        top, bottom = int(band[0]), int(band[-1])+1
        height = bottom-top
        if height < 8 or height > max(200,height_px*.22):
            continue
        cols = np.where(ink[top:bottom].sum(axis=0)>1)[0]
        if len(cols) < 6:
            continue
        margin = max(2,round(.22*height))
        crop = pixels[max(0,top-margin):bottom+margin,
                      max(0,int(cols[0])-margin):int(cols[-1])+margin+1]
        word, confidence = _read_line(crop,*reader)
        if word and confidence >= .5:
            yield word, confidence


def parse(path, overrides=None):
    from .jianpu_parser import from_lines
    from .ocr_tab import scan
    from .converter import convert_vector
    pages, tab_pages, probabilities = [], [], []
    try:
        reader = _recognizer()
        with fitz.open(path) as doc:
            for page in doc:
                pixels,zoom = _render(page)
                tab,probs = scan(pixels,zoom,lambda crop:_read_line(crop,*reader))
                probabilities.extend(probs)
                tab_pages.append(tab if probs else {'lines':[], 'chars':[]})
                pages.append([] if probs else list(_text_lines(pixels,reader)))
    except ImportError as exc:
        raise ValueError('OCR requires rapidocr-onnxruntime, Pillow and NumPy.') from exc
    if len(probabilities) >= 2 or probabilities and probabilities[0] >= .95:
        data = {'pages':tab_pages,'has_images':True}
        score, report = convert_vector(data,[[] for _ in pages],'gp7',overrides or {})
        report['dialect'] = 'ocr-tab'
        report['ocrConfidence'] = round(sum(probabilities)/len(probabilities),3)
        for d in report['barDiagnostics']:
            d['confidence'] = min(.4,d['confidence'])
        report['confidence'] = min(.4,report['confidence'])
        report['warnings'].append({'message':'Scanned TAB. Verify all frets, meter and barlines. '
                                   'Durations are inferred from spacing. Techniques require manual review.'})
        for i,page in enumerate(tab_pages,1):
            if not page['chars']:
                report['warnings'].append({'message':f'No TAB read on page {i}. Review the omitted page.'})
        return score, report
    lines = [(index,text) for index, page in enumerate(pages,1) for text,_ in page]
    values = [v for page in pages for _,v in page]
    try:
        score, report = from_lines(lines, len(pages), overrides or {}, ocr=True)
    except ValueError as exc:
        raise ValueError('OCR could not read the numbered notation. Use an upright, clear scan. '
                         'No clear TAB frets found. Image-only staff requires optical music recognition. '
                         + str(exc)) from exc
    report['ocrConfidence'] = round(sum(values)/max(1,len(values)),3)
    report['warnings'].append({'message':'OCR confidence measures characters only. Check each bar against the scan.'})
    return score, report

"""Launch the Live edition on its own port, sharing the desktop host."""
import os

PORT = 5181
TITLE = 'Bass Pro Live — 乐队现场看谱与智能跟谱'


def main():
    os.environ['BASSPRO_DEFAULT_EDITION'] = 'live'
    from run import main as serve
    serve(port_default=PORT, live_title=TITLE)


if __name__ == '__main__':
    main()

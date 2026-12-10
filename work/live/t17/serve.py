# 开发用包装：同一份服务端代码，但页面读 /tmp/t17/cur.html（不动 work/live/live_map_v2.html，8878 不受影响）
import sys, os
ROOT = '/Users/xiaofeiwu/Documents/my-test/game'
sys.path.insert(0, ROOT + '/work/live')
import live_map_v2 as V
V.HTML_PATH = os.environ.get('LM_HTML', '/tmp/t17/cur.html')
sys.exit(V.main())

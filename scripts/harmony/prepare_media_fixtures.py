"""Generate owned, non-model 4A fixtures with visible and audible time markers."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from PIL import Image,ImageDraw,ImageFont

ROOT=Path(__file__).resolve().parents[2]

def main():
 p=argparse.ArgumentParser();p.add_argument('--ffmpeg',required=True);a=p.parse_args()
 bundle=ROOT/'apps/harmony/media/payload';dest=bundle/'fixtures';dest.mkdir(parents=True,exist_ok=True);font=bundle/'fonts/NotoSansCJKsc-Regular.otf'
 image=Image.new('RGB',(640,360),'#203548');draw=ImageDraw.Draw(image);draw.text((45,140),'4A 静态图片 · 媒体验证',font=ImageFont.truetype(str(font),32),fill='white');image.save(dest/'image.png');image.save(dest/'image.jpg')
 for name,color in [('clip-a.mp4','blue'),('clip-b.mp4','green')]:
  # Paths contain no FFmpeg filter metacharacters in this generated fixture tree.
  vf=f"drawbox=x=0:y=0:w=80:h=80:color=white:t=fill:enable='lt(mod(t,1),0.08)',drawtext=fontfile='{font}':text='%{{pts\\:hms}}':fontsize=28:fontcolor=white:x=100:y=40"
  subprocess.run([a.ffmpeg,'-v','error','-y','-f','lavfi','-i',f'color=c={color}:s=640x360:r=30:d=6','-vf',vf,'-an','-c:v','libx264','-preset','fast','-pix_fmt','yuv420p','-movflags','+faststart',str(dest/name)],check=True)
 for name,freq,duration in [('bgm.wav',440,12),('voice.wav',880,8)]:
  expr=f'0.2*sin(2*PI*{freq}*t)*lt(mod(t,1),0.12)'
  subprocess.run([a.ffmpeg,'-v','error','-y','-f','lavfi','-i',f'aevalsrc={expr}:s=48000:d={duration}'.replace('mod(t,1)','mod(t\\,1)').replace('),0.12',')\\,0.12'),'-c:a','pcm_s16le',str(dest/name)],check=True)
 print(json.dumps(dict(source='OpenDirector procedural fixtures, no model requests',files=[dict(path=x.name,size=x.stat().st_size,sha256=hashlib.sha256(x.read_bytes()).hexdigest()) for x in sorted(dest.iterdir())]),indent=2))

if __name__=='__main__':main()

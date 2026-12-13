"""Owned 4B codec prerequisites: alpha image and matching flash/beep markers."""
import argparse
from pathlib import Path
import subprocess
from PIL import Image,ImageDraw
ROOT=Path(__file__).resolve().parents[2]

def main():
    p=argparse.ArgumentParser();p.add_argument('--ffmpeg',required=True);a=p.parse_args()
    dest=ROOT/'tests/fixtures/harmony/stage/media/codec-fixtures';dest.mkdir(exist_ok=True)
    def run(args):subprocess.run([a.ffmpeg,'-v','error','-nostdin','-y','-threads','1','-filter_threads','1',*args],check=True)
    image=Image.new('RGBA',(128,96),(0,0,0,0));draw=ImageDraw.Draw(image)
    draw.rectangle((32,16,95,79),fill=(220,40,70,255));draw.rectangle((16,8,31,31),fill=(20,160,90,128))
    image.save(dest/'alpha.webp',lossless=True,exact=True)
    tone=r'aevalsrc=0.2*sin(2*PI*660*t)*lt(mod(t\,1)\,0.12):s=48000:d=4'
    for name,codec in [('tone.mp3','libmp3lame'),('tone-vorbis.ogg','libvorbis'),('tone-opus.ogg','libopus')]:
        run(['-f','lavfi','-i',tone,'-c:a',codec,str(dest/name)])
    for name,video,audio in [('flash.webm','libvpx-vp9','libopus'),('flash.mp4','libx264','aac')]:
        run(['-f','lavfi','-i','testsrc2=s=320x180:r=30:d=4','-f','lavfi','-i',tone,
             '-vf',r"drawbox=x=0:y=0:w=40:h=40:color=white:t=fill:enable='lt(mod(t,1),0.08)'",
             '-c:v',video,*(['-preset','fast'] if video=='libx264' else ['-deadline','realtime','-cpu-used','6']),
             '-c:a',audio,'-pix_fmt','yuv420p','-threads','1',str(dest/name)])
    print('Generated six controlled codec inputs; no model requests.')
if __name__=='__main__':main()

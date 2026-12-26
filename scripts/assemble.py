"""Preflight and assemble a local paper edit as a portable OpenFilm project."""
import argparse
import json
import math
import re
import shutil
import subprocess
import sys
from html import escape
from pathlib import Path

def require(test, message):
    if not test:
        raise ValueError(message)

def number(x, label, lo=0, hi=1e8):
    require(type(x) in (int, float) and math.isfinite(x) and lo <= x <= hi,
            f'{label} 应介于 {lo} 和 {hi} 之间，收到 {x!r}')
    return x

def fields(obj, allowed, label):
    require(isinstance(obj, dict), f'{label} 需要 JSON 对象')
    bad = obj.keys() - set(allowed.split())
    require(not bad, f'{label} 含未知字段 {sorted(bad)}，请检查拼写')

def fmt(n):
    return f"{n:.7f}".rstrip("0").rstrip(".") or "0"

def stamp(n):
    m, ms = divmod(round(n*1000), 1000)
    h, m = divmod(m, 3600)
    m, s = divmod(m, 60)
    return f'{h:02}:{m:02}:{s:02}.{ms:03}'

def probe(p):
    require(p.is_file(), f'本地素材不存在 {p.name}')
    args = ['ffprobe','-v','error','-protocol_whitelist','file','-show_streams',
            '-show_format','-of','json',str(p)]
    z = subprocess.run(args, capture_output=True, timeout=60)
    require(z.returncode == 0, f'无法读取 {p.name} '+z.stderr.decode(errors='replace')[:200])
    return json.loads(z.stdout)

def add_voice(doc, path):
    manifest = json.loads(path.read_text('utf-8-sig'))
    audio = manifest['audio']
    cues = manifest['captions']
    require(isinstance(audio, list) and len(audio) == 1 and isinstance(cues, list) and cues,
            '配音清单需要一条配音轨和对应的字幕')
    track = dict(audio[0])
    src = track['src']
    require(isinstance(src, str) and not Path(src).is_absolute() and ':' not in src
            and not src.startswith(('/', chr(92))), '请用配音目录内的 WAV 文件')
    wav = (path.parent / src).resolve()
    require(wav.is_relative_to(path.parent) and wav.suffix.lower() == '.wav',
            '配音轨应为配音目录内的 WAV 文件')
    track['src'] = str(wav)
    doc.setdefault('audio', []).append(track)
    captions = doc.setdefault('captions', [])
    require(isinstance(captions, list), 'captions 应为数组')
    for cue in cues:
        if cue not in captions:
            captions.append(cue)
    captions.sort(key=lambda c: c[0])


def build(plan, folder, voice=None):
    doc = json.loads(plan.read_text('utf-8-sig'))
    fields(doc, 'size fps intent shots audio captions', '剪辑单')
    if voice:
        require(isinstance(doc.get('audio', []), list), 'audio 应为数组')
        add_voice(doc, voice.resolve())
    shots=doc['shots']
    require(isinstance(shots,list) and shots, '至少需要一个视频镜头')
    w,h=doc.get('size',[1920,1080])
    for v in (w,h):
        require(type(v) is int and 64<=v<=8192 and v%2==0, '宽高应为 64..8192 内的偶数')
    fps=number(doc.get('fps',30),'fps',1,120)
    ids=set()
    files={}
    def media(item,kind):
        uid=item['id']
        require(isinstance(uid,str) and re.fullmatch('[A-Za-z][A-Za-z0-9_-]{0,60}',uid)
                and uid not in ids, f'镜头或声音编号无效或重复 {uid}')
        ids.add(uid)
        path=item['src']
        require(isinstance(path,str) and not re.search(r'://|^[\\/]{2}',path),f'{uid} 请使用本地文件')
        f=(plan.parent/path).resolve()
        ext=f.suffix.lower()
        require(ext in {'.mp4','.webm','.m4v','.mov','.mkv','.mp3','.wav','.m4a','.flac','.aac','.ogg','.opus'},f'{uid} 请用本地视频或音频')
        if f not in files:
            files[f]=('assets/m%03d%s'%(len(files)+1,ext),probe(f))
        name,info=files[f]
        stream=next((x for x in info['streams'] if x['codec_type']==kind and
                     not x.get('disposition',{}).get('attached_pic')),None)
        require(stream is not None,f'{uid} 缺少 {kind} 轨')
        length=float(stream.get('duration') or info['format']['duration'])
        start=number(item.get('in',0),uid+'.in')
        end=number(item.get('out',length),uid+'.out')
        require(start<end<=length+0.002,f'{uid} 入出点超出素材时长 {length:.3f}s')
        end=min(length,end)
        require(end-start>=.001,f'{uid} 片段过短')
        item['src']=name
        return uid,f'{name}#t={fmt(start)},{fmt(end)}',end-start,stream,info
    start=0
    clips,overlays,css,pages,ledger=[],[],[],{},[]
    for shot in shots:
        fields(shot,'id src in out kind evidence label focus marks speed volume','镜头')
        uid,src,raw,stream,info=media(shot,'video')
        kind=shot.get('kind','capture')
        require(kind in ('capture','wait','simulation','illustration','footage'),f'{uid} 未知镜头类型')
        speed=number(shot.get('speed',1),uid+'.speed',0.1,100)
        require(kind!='capture' or speed==1,f'{uid} 关键操作保留原速。确认是等待后，单独截出 wait 段')
        duration=raw/speed
        require(duration*fps>=.999,f'{uid} 不足一帧')
        label=shot.get('label','')
        require(isinstance(label,str) and len(label)<=54,f'{uid} 标签请控制在 54 字以内')
        if kind=='simulation' and '模拟' not in label:
            label='模拟画面'+(' · '+label if label else '')
        if kind=='illustration' and '示意' not in label:
            label='示意图'+(' · '+label if label else '')
        if speed!=1:
            label=' · '.join(x for x in (label,'等待' if kind=='wait' else '',fmt(speed)+'×') if x)
        focus=shot.get('focus',[])
        marks=shot.get('marks',[])
        require(isinstance(focus,list) and isinstance(marks,list),f'{uid} focus 和 marks 应为数组')
        if focus or marks:
            require(abs(stream['width']/stream['height']-w/h)<.002 and
                    not any(s.get('rotation') for s in stream.get('side_data_list',[])) and
                    stream.get('sample_aspect_ratio','1:1') in ('1:1','N/A'),
                    f'{uid} 运镜及标点需要素材与画幅同宽高比、方形像素、无旋转元数据')
        keys=[]
        for t,z,x,y in focus:
            number(t,uid+'.t',0,duration+.000001)
            number(z,uid+'.zoom',1,10)
            number(x,uid+'.x',0,1); number(y,uid+'.y',0,1)
            require(not keys or t>keys[-1][0],f'{uid} 关键帧时间必须递增')
            def shift(v,n):
                edge=(z-1)*n/2
                return max(-edge,min(edge,(.5-v)*n*z))
            keys.append([t,z,shift(x,w),shift(y,h)])
        if not keys or keys[0][0]>0:
            keys.insert(0,[0,1,0,0])
        if keys[-1][0]<duration:
            keys.append([duration,*keys[-1][1:]])
        anim=''
        if focus:
            entries=[]
            for prop in ('scale','translate'):
                parts=[]
                for t,z,dx,dy in keys:
                    value=fmt(z) if prop=='scale' else f'{fmt(dx)}px {fmt(dy)}px'
                    parts.append(f'{fmt(min(100,t*100/duration))}%{{{prop}:{value};animation-timing-function:cubic-bezier(.333333,0,.666667,1)}}')
                css.append('@keyframes '+uid+'--'+prop+'{'+''.join(parts)+'}')
                entries.append(f'{uid}--{prop} {fmt(duration)}s linear both')
            anim=' style="animation:'+','.join(entries)+'"'
        volume=number(shot.get('volume',1),uid+'.volume',0,4)
        vol='muted' if volume==0 else f'volume="{fmt(volume)}"'
        clips.append(f'<video id="{uid}" src="{src}" at="{fmt(start)}" speed="{fmt(speed)}" {vol}{anim}></video>')
        if marks or label:
            for t,x,y in marks:
                number(t,uid+'.mark',0,duration)
                number(x,uid+'.x',0,1);number(y,uid+'.y',0,1)
            pages['fx-'+uid+'.html']=make_overlay(w,h,keys,marks,label)
            overlays.append(f'<iframe id="pf-{uid}-fx" src="fx-{uid}.html#t=0,{fmt(duration)}" at="{fmt(start)}"></iframe>')
            require('pf-'+uid+'-fx' not in ids,'使用了保留的效果编号')
            ids.add('pf-'+uid+'-fx')
        ledger.append(dict(id=uid,at=round(start,6),duration=round(duration,6),kind=kind,
                           source=src,speed=speed,shown=label,evidence=shot.get('evidence',''),
                           sourceAudio=any(s['codec_type']=='audio' for s in info['streams']) and volume>0))
        start+=duration
    require(isinstance(doc.get('audio',[]),list),'audio 应为数组')
    sounds=[]
    for sound in doc.get('audio',[]):
        fields(sound,'id src in out at volume fade','声音')
        uid,src,dur,_,_=media(sound,'audio')
        at=number(sound.get('at',0),uid+'.at')
        gain=number(sound.get('volume',1),uid+'.volume',0,4)
        require(at+dur<=start+.002,f'{uid} 超过画面尾点，检查配音或裁短音乐')
        a,b=sound.get('fade',[0,0])
        number(a,uid+'.fadeIn');number(b,uid+'.fadeOut')
        require(a+b<=dur+.001,f'{uid} 淡入淡出超过音频长度')
        data=json.dumps([{'fade':[a,b]}])
        sounds.append([f"""<audio id="{uid}" src="{src}" at="{fmt(at)}" volume="{fmt(gain)}" overrides='{data}'></audio>"""])
    vtt=['WEBVTT','','STYLE','::cue { font: 600 '+str(round(0.038*h))+'px "Microsoft YaHei", sans-serif; color: white; background: rgba(6,26,45,.85); text-shadow: 0 1px 2px #102b44; }','']
    srt=[]
    last=0
    require(isinstance(doc.get('captions',[]),list),'captions 应为数组')
    for j,c in enumerate(doc.get('captions',[]),1):
        a,b,txt,*extra=c
        require(len(extra)<=1,'字幕仅支持一个可选行位置')
        number(a,'字幕开始');number(b,'字幕结束')
        require(last<=a and round(b*1000)>round(a*1000) and b<=start+.001,f'第 {j} 条字幕越界或重叠')
        require(isinstance(txt,str) and txt.strip() and '\n' not in txt and '\r' not in txt, f'第 {j} 条字幕应为非空单行')
        last=b
        row=number(extra[0] if extra else 91,'字幕行位置',5,96)
        interval=stamp(a)+' --> '+stamp(b)
        srt.extend([str(j),interval.replace('.',','),txt,''])
        vtt.extend(['cue'+str(j),interval+f' line:{row}% position:50% align:center size:94%',escape(txt),''])
    cap=['<track kind="captions" src="captions.vtt" srclang="zh" label="中文字幕">'] if srt else []
    tracks='\n'.join('<section>\n'+'\n'.join(track)+'\n</section>' for track in [cap,overlays,clips,*sounds] if track)
    film=f'<!doctype html><html lang="zh"><head><meta charset="utf-8"><meta name="viewport" content="width={w}, height={h}"><style>\n'+'\n'.join(css)+'</style></head>\n<body>\n'+tracks+'\n</body></html>\n'
    result=dict(intent=doc.get('intent',''),duration=round(start,6),fps=fps,frame=[w,h],shots=ledger,
                audio=len(sounds),captions=len(srt)//4)
    if folder:
        folder.mkdir(parents=True,exist_ok=False)
        (folder/'assets').mkdir()
        for f,(path,_) in files.items():
            shutil.copyfile(f,folder/path)
        for name,txt in pages.items():
            (folder/name).write_text(txt,'utf8')
        if srt:
            (folder/'captions.vtt').write_text('\n'.join(vtt)+'\n','utf8')
            (folder/'captions.srt').write_text('\n'.join(srt)+'\n','utf8')
        for name,data in [('edit.json',doc),('timeline.json',result)]:
            (folder/name).write_text(json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False)+'\n','utf8')
        (folder/'film.html').write_text(film,'utf8')
    return result

def make_overlay(w,h,keys,marks,label):
    tag=f'<div id="tag">{escape(label)}</div>' if label else ''
    # The mark is mapped through the same smoothstep and clamped camera as the video track.
    return f"""<!doctype html><html lang="zh"><meta charset="utf-8">
<style>
body{{margin:0;overflow:hidden}}
#tag{{position:absolute;top:4.7%;right:3.8%;max-width:84%;padding:.48em .9em;border-radius:1em;
background:#0b2947e8;color:#f4fbff;font:600 {round(min(w,h)*.029)}px/1.26 "Microsoft YaHei",sans-serif;
border:1px solid #e6fbff60;box-shadow:0 3px 20px #153b581c}}
#ring{{position:absolute;border:4px solid #008bd2;width:{round(w*.024)}px;aspect-ratio:1;border-radius:50%;box-shadow:0 0 0 3px white;opacity:0}}
</style>{tag}<div id="ring"></div>
<script>
const keys={json.dumps(keys)},hits={json.dumps(marks)},W={w},H={h},dot=document.getElementById("ring");
"""+r"""
window.film={width:W,height:H,frame(t){
  dot.style.opacity=0;
  const hit=hits.find(a=>t>=a[0]-.1&&t<a[0]+.36);
  if(!hit)return;
  let j=keys.findIndex(k=>k[0]>t);
  if(j<0)j=keys.length-1;
  const a=keys[Math.max(0,j-1)],b=keys[j];
  let u=Math.min(1,Math.max(0,(t-a[0])/(b[0]-a[0]||1))); u=u*u*(3-2*u);
  const [,scale,dx,dy]=a.map((x,i)=>x+(b[i]-x)*u),p=(t-hit[0]+.1)/.46;
  dot.style.left=(.5+(hit[1]-.5)*scale)*W+dx+'px';
  dot.style.top=(.5+(hit[2]-.5)*scale)*H+dy+'px';
  dot.style.transform='translate(-50%,-50%) scale('+(.55+p*.85)+')';
  dot.style.opacity=Math.max(0,Math.min(1,p*6,(1-p)*1.45));
}};
</script></html>"""

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    sub=cli.add_subparsers(dest='action',required=True)
    for cmd in ('check','build'):
        p=sub.add_parser(cmd)
        p.add_argument('plan',type=Path)
        p.add_argument('--voice', type=Path, help='导入本地配音清单 voice.json 和同步字幕')
        if cmd=='build':p.add_argument('--out',required=True,type=Path)
    p=sub.add_parser('probe')
    p.add_argument('file',type=Path,nargs='+')
    args=cli.parse_args()
    try:
        if args.action=='probe':
            for f in args.file:
                info=probe(f.resolve())
                print(f.name,info['format'].get('duration'),[{k:v for k,v in s.items() if k in
                    ('codec_type','codec_name','width','height','avg_frame_rate','duration','channels','sample_rate')} for s in info['streams']])
        else:
            result=build(args.plan.resolve(),getattr(args,'out',None),args.voice)
            print(json.dumps(result,ensure_ascii=False,indent=2))
    except (OSError,ValueError,KeyError,IndexError,TypeError,OverflowError,subprocess.TimeoutExpired) as exc:
        print('未完成，请检查素材与剪辑单。',exc,file=sys.stderr)
        return 2
    return 0

if __name__=='__main__':
    sys.exit(main())

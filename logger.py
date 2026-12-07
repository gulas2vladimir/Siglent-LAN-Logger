import argparse, csv, math, re, socket, threading, queue, time, random
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from analysis_view import AnalysisView


def parse(reply):
    out=[]
    for key in ('PKPK','RMS'):
        m=re.search(r'(?:^|[ ,])'+key+r'\s*,\s*([-+]?\d+(?:\.\d*)?(?:E[-+]?\d+)?)\s*V(?:,|\s|$)',reply,re.I)
        v=float(m.group(1)) if m else math.nan
        out.append(v if math.isfinite(v) and 0<=v<1e10 else math.nan)
    return out

class Scope:
    def __init__(self,host):
        self.sock=socket.create_connection((host,5025),timeout=3)
        self.file=self.sock.makefile('rb')
    def query(self,cmd):
        self.sock.sendall((cmd+'\n').encode())
        line=self.file.readline(65536)
        if not line: raise ConnectionError('Connection closed')
        return line.decode('ascii',errors='replace').strip()
    def close(self):
        self.file.close(); self.sock.close()

DEFAULT_HOST='192.168.0.187'

class App:
    def __init__(self,root,host=DEFAULT_HOST):
        self.root=root; root.title('Siglent LAN Logger 1.1'); root.geometry('1050x720')
        self.q=queue.Queue(); self.stop=threading.Event(); self.running=False; self.data=[]; self.channels=[]
        f=ttk.Frame(root,padding=10); f.pack(fill='x')
        self.host=tk.StringVar(value=host); self.interval=tk.StringVar(value='0.5'); self.duration=tk.StringVar(value='60'); self.threshold=tk.StringVar(value='50'); self.demo=tk.BooleanVar(); self.metric=tk.StringVar(value='Vpp')
        for i,(label,var) in enumerate([('IP',self.host),('Interval (s)',self.interval),('Duration (min)',self.duration),('Drop below (% baseline)',self.threshold)]):
            ttk.Label(f,text=label).grid(row=0,column=i,sticky='w'); ttk.Entry(f,textvariable=var,width=20).grid(row=1,column=i,padx=4)
        self.ch=[tk.BooleanVar(value=i<2) for i in range(4)]
        for i,v in enumerate(self.ch): ttk.Checkbutton(f,text=f'CH{i+1}',variable=v).grid(row=2,column=i,sticky='w')
        ttk.Checkbutton(f,text='Demo (no scope)',variable=self.demo).grid(row=3,column=0,sticky='w')
        self.startbtn=ttk.Button(f,text='Start',command=self.start); self.startbtn.grid(row=3,column=1)
        self.stopbtn=ttk.Button(f,text='Stop',command=self.stop.set,state='disabled'); self.stopbtn.grid(row=3,column=2)
        ttk.Combobox(f,textvariable=self.metric,values=['Vpp','RMS'],state='readonly',width=10).grid(row=3,column=3)
        self.analysis = None
        self.recording_path = None
        ttk.Button(f, text='Analyze recordings', command=self.open_analysis).grid(
            row=4, column=0, pady=(6, 0), sticky='w')
        self.analyze_last = ttk.Button(f, text='Analyze last recording', state='disabled',
                                       command=lambda: self.open_analysis(self.recording_path))
        self.analyze_last.grid(row=4, column=1, columnspan=2, pady=(6, 0), sticky='w')
        self.status=tk.StringVar(value='Ready'); ttk.Label(root,textvariable=self.status,wraplength=1000).pack(fill='x',padx=12)
        self.canvas=tk.Canvas(root,bg='#ffffff',height=390); self.canvas.pack(fill='both',expand=True,padx=12,pady=8)
        self.events=tk.Text(root,height=8,state='disabled'); self.events.pack(fill='x',padx=12,pady=8)
        self.colors=['#a77800','#0085a3','#b12b90','#25863b']; root.after(100,self.refresh); root.protocol('WM_DELETE_WINDOW',self.close)
    def open_analysis(self, path=None):
        if self.analysis is None or not self.analysis.window.winfo_exists():
            self.analysis = AnalysisView(self.root)
        if path:
            self.analysis.load_primary(path)
        self.analysis.window.lift()
        self.analysis.window.focus_set()

    def close(self):
        if self.running: self.stop.set(); self.root.after(200,self.close)
        else: self.root.destroy()
    def log(self,s):
        self.events.config(state='normal'); self.events.insert('end',s+'\n'); self.events.see('end'); self.events.config(state='disabled')
    def start(self):
        try:
            interval=float(self.interval.get()); duration=float(self.duration.get())*60; threshold=float(self.threshold.get())/100
            channels=[i+1 for i,v in enumerate(self.ch) if v.get()]
            if not channels or not all(map(math.isfinite,[interval,duration,threshold])) or not (interval>=0.1 and duration>0 and 0<threshold<1): raise ValueError()
        except ValueError: messagebox.showerror('Settings','Select channels; interval >= 0.1 s, duration > 0, threshold 0–100%.'); return
        path=filedialog.asksaveasfilename(defaultextension='.csv',initialfile='siglent_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'.csv',filetypes=[('CSV','*.csv')])
        if not path:return
        self.analyze_last.config(state='disabled')
        self.recording_path = path
        self.data=[]; self.channels=channels; self.stop.clear(); self.running=True; self.startbtn.config(state='disabled'); self.stopbtn.config(state='normal'); self.status.set('Connecting…')
        threading.Thread(target=self.worker,args=(self.host.get(),interval,duration,threshold,channels,path,self.demo.get()),daemon=True).start()
    def worker(self,host,interval,duration,threshold,channels,path,demo):
        scope=None
        try:
            if not demo: scope=Scope(host); self.q.put(('event',scope.query('*IDN?')))
            else: self.q.put(('event','DEMO: simulated values'))
            base={c:[] for c in channels}; active={c:False for c in channels}; start=time.monotonic(); deadline=start
            with open(path,'w',newline='') as f, open(str(Path(path).with_suffix(''))+'_events.csv','w',newline='') as e:
                w=csv.writer(f); ew=csv.writer(e); w.writerow(['timestamp','elapsed_s']+[f'CH{c}_{m}_V' for c in channels for m in ['Vpp','RMS']]); ew.writerow(['timestamp','elapsed_s','channel','event','Vpp_V','baseline_V']); f.flush(); e.flush()
                while not self.stop.is_set() and time.monotonic()-start<duration:
                    t=time.monotonic()-start; stamp=datetime.now().astimezone().isoformat(timespec='milliseconds'); vals=[]
                    for c in channels:
                        if demo:
                            v=(5/c)*(1+random.uniform(-.02,.02)); v*=.05 if c==2 and 12<t%30<16 else 1; pair=[v,v/(2*math.sqrt(2))]
                        else: pair=parse(scope.query(f'C{c}:PAVA? ALL'))
                        vals.extend(pair); v=pair[0]
                        if math.isfinite(v):
                            if len(base[c])<10:
                                if v>0:base[c].append(v)
                            else:
                                b=sorted(base[c])[5]; low=v<b*threshold
                                if low!=active[c]:
                                    active[c]=low; event='DROP' if low else 'RECOVERY'; ew.writerow([stamp,round(t,3),c,event,v,b]); e.flush(); self.q.put(('event',f'{t:.1f}s CH{c} {event}: {v:.4g} V (baseline {b:.4g} V)'))
                        else: self.q.put(('event',f'{t:.1f}s CH{c}: invalid measurement'))
                    w.writerow([stamp,round(t,3)]+[v if math.isfinite(v) else '' for v in vals]); f.flush(); self.q.put(('data',(t,vals)))
                    deadline=max(deadline+interval,time.monotonic()); self.stop.wait(max(0,deadline-time.monotonic()))
            self.q.put(('event','Saved: '+path))
        except Exception as exc:self.q.put(('event','ERROR: '+str(exc)))
        finally:
            if scope:scope.close()
            self.q.put(('done',None))
    def refresh(self):
        try:
            while True:
                kind,value=self.q.get_nowait()
                if kind=='data':self.data.append(value); self.status.set(f'Elapsed {value[0]:.1f} s | '+ ' | '.join(f'CH{c}: {value[1][2*i]:.4g} Vpp / {value[1][2*i+1]:.4g} Vrms' for i,c in enumerate(self.channels)))
                elif kind=='event':self.log(value)
                else:
                    self.running = False
                    self.startbtn.config(state='normal')
                    self.stopbtn.config(state='disabled')
                    self.status.set('Stopped — see event log and CSV')
                    if self.data:
                        self.analyze_last.config(state='normal')
        except queue.Empty:pass
        self.draw(); self.root.after(300,self.refresh)
    def draw(self):
        cv=self.canvas; cv.delete('all'); W=cv.winfo_width(); H=cv.winfo_height(); x0=65; y0=H-35; top=25; right=W-20
        if W<150 or H<100:return
        k=0 if self.metric.get()=='Vpp' else 1; end=max(10,self.data[-1][0] if self.data else 10); ymax=max([.001]+[v[2*i+k] for _,v in self.data for i in range(len(self.channels)) if math.isfinite(v[2*i+k])])*1.1
        for j in range(6):
            y=y0-(y0-top)*j/5; x=x0+(right-x0)*j/5; cv.create_line(x0,y,right,y,fill='#dddddd'); cv.create_text(x0-8,y,text=f'{ymax*j/5:.3g}',anchor='e'); cv.create_text(x,y0+15,text=f'{end*j/300:.1f}m')
        cv.create_text(x0,10,text=self.metric.get()+' (V)',anchor='w')
        for i,c in enumerate(self.channels):
            points=[]
            for t,vals in self.data:
                v=vals[2*i+k]
                if not math.isfinite(v):
                    if len(points)>=4:cv.create_line(*points,fill=self.colors[c-1])
                    points=[];continue
                p=(x0+(right-x0)*t/end,y0-(y0-top)*v/ymax)
                points.extend(p)
            if len(points)>=4:cv.create_line(*points,fill=self.colors[c-1])
            cv.create_text(x0+100+i*70,10,text=f'CH{c}',fill=self.colors[c-1])

def parse_args():
    parser=argparse.ArgumentParser(description='Log Vpp/RMS measurements from a Siglent oscilloscope over LAN.')
    parser.add_argument('ip',nargs='?',default=None,help=f'oscilloscope IP address or hostname (default: {DEFAULT_HOST})')
    parser.add_argument('--ip',dest='ip_option',metavar='IP',help='same as the positional IP argument')
    args=parser.parse_args()
    if args.ip and args.ip_option and args.ip!=args.ip_option: parser.error('IP given twice with different values')
    return args.ip or args.ip_option or DEFAULT_HOST

if __name__=='__main__':
    host=parse_args(); root=tk.Tk(); App(root,host); root.mainloop()

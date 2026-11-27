import queue
import json
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from datetime import datetime
from PIL import Image, ImageTk, ImageOps
from engine import Controller, SENSORS
import serial

HERE=Path(__file__).resolve().parent
SENSOR_COORDINATES={'S1':(45.746251,21.228425)}

class App:
    def __init__(self,root):
        self.root=root
        self.controller=None
        self.events=queue.Queue()
        self.busy=self.armed=self.verified=self.connected=False
        self.closing=False
        self.background=Image.open(HERE/'background.png').convert('RGB')
        self.sensor_stop=threading.Event()
        self.sensor_worker=None
        self.sensor_connected=False
        self.last_sensor_state=None
        root.title('مراقبة الغابة أرض–جو | Onboard field mission')
        root.geometry('1180x780')
        root.minsize(1000,720)
        self.canvas=tk.Canvas(root,highlightthickness=0,bg='#102033')
        self.canvas.pack(fill='both',expand=True)
        self.bg_id=self.canvas.create_image(0,0,anchor='nw')
        self.panel=tk.Frame(self.canvas,bg='#101e2c',padx=22,pady=18)
        self.panel_id=self.canvas.create_window(22,22,anchor='nw',window=self.panel,width=710)
        self.label('مراقبة الغابة أرض–جو',26,'#ffffff')
        self.label('S1 alert • onboard AUTO route • RTL landing',11,'#8ed6e6')
        row=tk.Frame(self.panel,bg='#101e2c');row.pack(fill='x',pady=12)
        self.mode=tk.StringVar(value='REAL COM11 — onboard AUTO mission')
        self.modebox=ttk.Combobox(row,textvariable=self.mode,state='readonly',width=31,
            values=['SITL — flight demo','REAL COM11 — onboard AUTO mission'])
        self.modebox.pack(side='left')
        self.connect_btn=ttk.Button(row,text='Connect',command=self.connect);self.connect_btn.pack(side='left',padx=8)
        self.disconnect_btn=ttk.Button(row,text='Disconnect',command=self.disconnect);self.disconnect_btn.pack(side='left')
        self.status=tk.StringVar(value='Disconnected')
        self.flight=tk.StringVar(value='Flight: no live data')
        self.gps=tk.StringVar(value='GPS: no live data')
        self.position=tk.StringVar(value='Global position: no live data')
        self.battery=tk.StringVar(value='Battery: no live data')
        for value in (self.status,self.flight,self.gps,self.position,self.battery):
            tk.Label(self.panel,textvariable=value,bg='#101e2c',fg='white',anchor='w').pack(fill='x',pady=2)
        sensor_row=tk.Frame(self.panel,bg='#101e2c');sensor_row.pack(fill='x',pady=6)
        self.sensor_status=tk.StringVar(value='S1 PIR: disconnected (COM9)')
        tk.Label(sensor_row,textvariable=self.sensor_status,bg='#101e2c',fg='#8ed6e6').pack(side='left')
        self.sensor_btn=ttk.Button(sensor_row,text='Connect S1 / COM9',command=self.connect_sensor)
        self.sensor_btn.pack(side='left',padx=12)
        self.auto_s1=tk.BooleanVar(value=False)
        ttk.Checkbutton(self.panel,text='Enable one onboard S1 mission on next MOTION alert (real COM11)',
                        variable=self.auto_s1).pack(anchor='w',pady=3)
        self.label('S1 fixed location: 45.746251, 21.228425 (operator supplied)',10,'#8ed6e6')
        self.home=tk.StringVar(value='Launch HOME: waiting for autopilot GPS/arming')
        tk.Label(self.panel,textvariable=self.home,bg='#101e2c',fg='#8ed6e6',anchor='w').pack(fill='x',pady=2)
        self.label('Onboard AUTO: 8 m height; S1 + 3 m loop; max 100 m from launch; RTL lands at HOME.',10,'#ffd58a')
        self.label('SENSOR LOCATIONS — SITL offsets from launch, metres',10,'#8ed6e6')
        self.selections={}
        for key,(north,east) in SENSORS.items():
            var=tk.BooleanVar(value=key=='S1');self.selections[key]=var
            ttk.Checkbutton(self.panel,text=f'{key}    North {north:g} m    East {east:g} m',variable=var).pack(anchor='w',pady=3)
        self.survey=tk.BooleanVar(value=True)
        ttk.Checkbutton(self.panel,text='Four headings at each location: 0°, 90°, 180°, 270°',variable=self.survey).pack(anchor='w',pady=8)
        self.label('Yaw scan in place; not an orbit. Camera events are simulated.',10,'#ffd58a')
        row=tk.Frame(self.panel,bg='#101e2c');row.pack(fill='x',pady=10)
        self.start_btn=ttk.Button(row,text='Simulate selected sensors',command=self.start);self.start_btn.pack(side='left')
        self.land_btn=ttk.Button(row,text='LAND — SITL',command=self.land);self.land_btn.pack(side='left',padx=8)
        ttk.Button(row,text='Choose background',command=self.choose_background).pack(side='left')
        row=tk.Frame(self.panel,bg='#101e2c');row.pack(fill='x',pady=3)
        self.goto_btn=ttk.Button(row,text='Manual S1 waypoint — disabled',command=self.goto_s1)
        self.goto_btn.pack(side='left',padx=8)
        self.rtl_btn=ttk.Button(row,text='RETURN HOME — REAL',command=self.real_rtl)
        self.rtl_btn.pack(side='left',padx=8)
        self.phase=tk.StringVar(value='Mission: IDLE')
        tk.Label(self.panel,textvariable=self.phase,bg='#101e2c',fg='#8ed6e6',font=('Segoe UI',12,'bold')).pack(anchor='w',pady=4)
        self.output=tk.Text(self.panel,height=12,bg='#08131e',fg='#d9e6ef',wrap='word',state='disabled',font=('Consolas',9))
        self.output.pack(fill='both',expand=True)
        self.label('Requires AUTO_OPTIONS bit 1, FS_OPTIONS bit 1, RC failsafe and RTL_ALT_FINAL=0.',10,'#ffd58a')
        root.bind('<Configure>',self.resize)
        root.protocol('WM_DELETE_WINDOW',self.close)
        self.log('SITL: select one or several sensors, then start after connection verification.')
        self.log('Physical drone: use COM11 to inspect GPS, compass messages and parameters.')
        self.log('S1 PIR: connect COM9 to log real motion alerts; close Arduino Serial Monitor first.')
        self.buttons();root.after(100,self.refresh)

    def connect_sensor(self):
        if self.sensor_worker and self.sensor_worker.is_alive():
            self.sensor_stop.set()
            self.sensor_status.set('S1 PIR: disconnecting...')
            return
        self.sensor_stop.clear()
        self.sensor_status.set('S1 PIR: connecting to COM9...')
        self.sensor_btn.configure(state='disabled')
        self.sensor_worker=threading.Thread(target=self.read_sensor,daemon=True)
        self.sensor_worker.start()

    def read_sensor(self):
        try:
            with serial.Serial('COM9',115200,timeout=0.5) as port:
                self.events.put(('sensor_connected',None))
                while not self.sensor_stop.is_set():
                    line=port.readline().decode('utf-8',errors='replace').strip()
                    if line in ('SENSOR=S1;EVENT=MOTION','SENSOR=S1;EVENT=CLEAR'):
                        self.events.put(('sensor_line',line))
        except (serial.SerialException,OSError) as exc:
            self.events.put(('sensor_error',str(exc)))
        finally:
            self.events.put(('sensor_stopped',None))

    def sensor_event(self,line):
        state=line.rsplit('=',1)[-1]
        if state==self.last_sensor_state:return
        self.last_sensor_state=state
        if state=='CLEAR':
            self.sensor_status.set('S1 PIR: clear (COM9)')
            self.log('S1: clear')
            return
        self.sensor_status.set('S1 PIR: MOTION DETECTED (COM9)')
        entry={'time':datetime.now().astimezone().isoformat(timespec='seconds'),
               'sensor':'S1','event':'motion_detected','source':'ESP32_PIR_COM9',
               'latitude':SENSOR_COORDINATES['S1'][0],
               'longitude':SENSOR_COORDINATES['S1'][1],
               'location_source':'operator_supplied_unverified',
               'flight_command_sent':False}
        try:
            with (HERE/'events.jsonl').open('a',encoding='utf-8') as output:
                output.write(json.dumps(entry,ensure_ascii=False)+'\n')
            self.log('S1: physical PIR motion alert saved in events.jsonl')
            if self.auto_s1.get():
                self.auto_s1.set(False)  # One alert per explicit enable; no repeated launches.
                if self.controller and not self.controller.simulation and self.connected:
                    self.controller.requests.put(('REAL_AUTO_S1',None))
                    self.log('S1: automatic mission requested; waiting for aircraft preflight checks.')
                else:self.log('S1: automatic mission unavailable without real COM11 connection.')
        except OSError as exc:self.log(f'Could not save S1 alert: {exc}')

    def label(self,text,size,color):
        tk.Label(self.panel,text=text,font=('Segoe UI',size),bg='#101e2c',fg=color,anchor='w').pack(fill='x',pady=4)

    def resize(self,event):
        if event.widget is not self.root:return
        size=(max(event.width,1),max(event.height,1))
        self.photo=ImageTk.PhotoImage(ImageOps.fit(self.background,size))
        self.canvas.itemconfigure(self.bg_id,image=self.photo)
        self.canvas.coords(self.panel_id,max(22,event.width-732),22)
        self.canvas.itemconfigure(self.panel_id,height=max(event.height-44,680))

    def choose_background(self):
        p=filedialog.askopenfilename(filetypes=[('Images','*.png *.jpg *.jpeg *.webp')])
        if p:
            try:
                self.background=Image.open(p).convert('RGB')
                self.background.save(HERE/'background.png')
                self.root.event_generate('<Configure>')
            except Exception as e:self.log(str(e))

    def log(self,text):
        self.output.configure(state='normal')
        self.output.insert('end',f'[{datetime.now():%H:%M:%S}] {text}\n')
        self.output.see('end');self.output.configure(state='disabled')

    def buttons(self):
        running=self.controller is not None
        self.connect_btn.configure(state='disabled' if running else 'normal')
        self.modebox.configure(state='disabled' if running else 'readonly')
        self.disconnect_btn.configure(state='normal' if self.connected and not self.busy and not self.armed else 'disabled')
        can=self.connected and self.verified and not self.busy and not self.armed
        self.start_btn.configure(state='normal' if can else 'disabled')
        self.land_btn.configure(state='normal' if self.connected and self.verified and self.armed else 'disabled')
        physical=self.connected and self.controller is not None and not self.controller.simulation
        self.goto_btn.configure(state='disabled')
        self.rtl_btn.configure(state='normal' if physical and self.armed else 'disabled')

    def connect(self):
        if self.controller:return
        self.connected=self.verified=self.busy=self.armed=False
        self.controller=Controller(self.mode.get().startswith('SITL'),self.events,HERE)
        self.controller.start();self.status.set('Connecting...');self.buttons()

    def disconnect(self):
        if self.controller and not self.busy and not self.armed:
            self.controller.requests.put(('STOP',None))

    def start(self):
        selected=[s for s,v in self.selections.items() if v.get()]
        if not selected:self.log('Select at least one sensor.');return
        if not self.controller or not self.verified or self.busy or self.armed:return
        self.controller.requests.put(('START',dict(sensors=selected,survey=self.survey.get())))

    def land(self):
        if self.controller:self.controller.requests.put(('LAND',None))

    def goto_s1(self):
        if not self.controller or self.controller.simulation:return
        if messagebox.askyesno('Send real drone waypoint',
            'Command the airborne drone toward S1 (45.746251, 21.228425)?\n'
            'Only if armed in GUIDED, within 30 m, with fresh GPS and at 3–30 m altitude.\n'
            'Keep the RC pilot ready to take control. Proceed?'):
            self.controller.requests.put(('REAL_GOTO_S1',None))

    def real_rtl(self):
        if self.controller and not self.controller.simulation:
            self.controller.requests.put(('REAL_RTL',None))

    def close(self):
        if self.busy or self.armed:
            self.log('Land and wait for disarming before closing.');return
        if self.controller and not self.connected:
            self.log('Wait for connection attempt to finish.');return
        self.closing=True
        self.sensor_stop.set()
        if self.controller:self.disconnect()
        else:self.root.destroy()

    def refresh(self):
        for _ in range(300):
            try:kind,value=self.events.get_nowait()
            except queue.Empty:break
            if kind=='log':self.log(value)
            elif kind=='sensor_connected':
                self.sensor_connected=True
                self.sensor_status.set('S1 PIR: connected (COM9)')
                self.sensor_btn.configure(text='Disconnect S1',state='normal')
                self.log('S1 PIR connected on COM9')
            elif kind=='sensor_line':self.sensor_event(value)
            elif kind=='sensor_error':self.log('S1 serial error: '+value)
            elif kind=='sensor_stopped':
                self.sensor_connected=False
                self.last_sensor_state=None
                self.sensor_status.set('S1 PIR: disconnected (COM9)')
                self.sensor_btn.configure(text='Connect S1 / COM9',state='normal')
            elif kind=='connected':self.connected=True;self.status.set('Connected: '+value)
            elif kind=='verified':self.verified=True;self.log('SITL verified')
            elif kind=='battery':self.battery.set(f'Battery: {value:.2f} V')
            elif kind=='gps':self.gps.set('GPS: '+value)
            elif kind=='global_position':self.position.set('Global position: '+value)
            elif kind=='home':self.home.set(f'Launch HOME: {value[0]:.7f}, {value[1]:.7f}')
            elif kind=='flight':
                self.armed=value['armed'];self.flight.set(f"Mode: {value['mode']} | Armed: {value['armed']} | Status: {value['status']}")
            elif kind=='busy':self.busy=value
            elif kind=='stage':self.phase.set('Mission: '+value);self.log('Mission: '+value)
            elif kind=='stopped':
                unknown=self.busy or self.armed
                self.controller=None
                self.connected=self.verified=self.busy=self.armed=False
                self.status.set('Disconnected — outcome unknown' if unknown else 'Disconnected')
                self.flight.set('Flight: no live data');self.gps.set('GPS: no live data');self.position.set('Global position: no live data');self.battery.set('Battery: no live data')
                if unknown:self.phase.set('Mission: UNKNOWN — inspect Mission Planner')
                if self.closing:self.root.destroy();return
            self.buttons()
        self.root.after(100,self.refresh)

if __name__=='__main__':
    root=tk.Tk();App(root);root.mainloop()

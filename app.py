import queue
import json
import os
import shutil
import threading
import time
import tkinter as tk
import uuid
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from datetime import datetime
from PIL import Image, ImageTk, ImageOps
from engine import Controller, SENSORS
from phone_portal import PhonePortal
from sensor_registry import SensorRegistry
from camera_capture import normalize_camera_base, capture_photos, record_video
from camera_archive import arm_timer, sync_photos
import serial

HERE=Path(__file__).resolve().parent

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
        self.auto_enabled=False
        self.image_results=[]
        self.latest_video=None
        self.camera_job=None
        self.camera_abort=threading.Event()
        self.offline_camera=False
        self.offline_url=''
        self.archive_syncing=False
        self.registry=SensorRegistry(HERE/'sensors.json')
        self.portal=None
        settings_path=HERE/'settings.json'
        try:settings=json.loads(settings_path.read_text(encoding='utf-8')) if settings_path.exists() else {}
        except (OSError,ValueError):settings={}
        model_path=os.environ.get('FOREST_SMOKE_CHECKPOINT') or settings.get('smoke_checkpoint')
        self.checkpoint=Path(model_path) if model_path else None
        self.camera_url=tk.StringVar(value=settings.get('camera_url',''))
        self.camera_key=tk.StringVar(value=settings.get('camera_key',''))
        self.timed_camera=tk.BooleanVar(value=False)
        self.altitude=tk.StringVar(value='15')
        self.hold_time=tk.StringVar(value='25')
        self.camera_duration=tk.StringVar(value='180')
        root.title('Forest Monitor Ground–Air | Onboard field mission')
        root.geometry('1180x780')
        root.minsize(1000,720)
        self.canvas=tk.Canvas(root,highlightthickness=0,bg='#102033')
        self.scrollbar=ttk.Scrollbar(root,orient='vertical',command=self.canvas.yview)
        self.scrollbar.pack(side='right',fill='y')
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side='left',fill='both',expand=True)
        self.bg_id=self.canvas.create_image(0,0,anchor='nw')
        self.panel=tk.Frame(self.canvas,bg='#101e2c',padx=22,pady=18)
        self.panel_id=self.canvas.create_window(22,22,anchor='nw',window=self.panel,width=710)
        self.panel.bind('<Configure>',lambda _event:self.canvas.configure(scrollregion=self.canvas.bbox('all')))
        self.canvas.bind_all('<MouseWheel>',lambda event:self.canvas.yview_scroll(-int(event.delta/120),'units'))
        self.label('Forest Monitor Ground–Air',26,'#ffffff')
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
        self.auto_s1.trace_add('write',lambda *_:setattr(self,'auto_enabled',self.auto_s1.get()))
        ttk.Checkbutton(self.panel,text='Enable one onboard S1 mission on next MOTION alert (real COM11)',
                        variable=self.auto_s1).pack(anchor='w',pady=3)
        self.capture_hold=tk.BooleanVar(value=False)
        ttk.Checkbutton(self.panel,text='At S1: hold 18 s, settle 3 s, capture 3 photos and a 5 s clip',
                        variable=self.capture_hold).pack(anchor='w',pady=3)
        ttk.Checkbutton(self.panel,text='Offline camera timer: take a photo every 3 s during flight; sync after return',
                        variable=self.timed_camera).pack(anchor='w',pady=3)
        row=tk.Frame(self.panel,bg='#101e2c');row.pack(fill='x',pady=3)
        for title,var,width in [('Altitude (m)',self.altitude,5),('S1 hold (s)',self.hold_time,5),
                                ('Camera timer (s)',self.camera_duration,6)]:
            tk.Label(row,text=title,bg='#101e2c',fg='white').pack(side='left',padx=3)
            ttk.Entry(row,textvariable=var,width=width).pack(side='left',padx=3)
        camera_row=tk.Frame(self.panel,bg='#101e2c');camera_row.pack(fill='x',pady=3)
        tk.Label(camera_row,text='Camera HTTP address:',bg='#101e2c',fg='white').pack(side='left')
        ttk.Entry(camera_row,textvariable=self.camera_url,width=28).pack(side='left',padx=6)
        ttk.Button(camera_row,text='Save camera URL',command=self.save_camera_url).pack(side='left')
        ttk.Button(camera_row,text='Test photo',command=self.test_camera).pack(side='left',padx=6)
        row=tk.Frame(self.panel,bg='#101e2c');row.pack(fill='x',pady=3)
        tk.Label(row,text='Camera archive key:',bg='#101e2c',fg='white').pack(side='left')
        ttk.Entry(row,textvariable=self.camera_key,width=27,show='*').pack(side='left',padx=6)
        ttk.Button(row,text='Sync camera photos',command=self.sync_archive).pack(side='left')
        self.sensor_location=tk.StringVar()
        self.update_location()
        tk.Label(self.panel,textvariable=self.sensor_location,bg='#101e2c',fg='#8ed6e6',anchor='w').pack(fill='x',pady=3)
        row=tk.Frame(self.panel,bg='#101e2c');row.pack(fill='x',pady=3)
        ttk.Button(row,text='Start phone sensor page',command=self.start_phone).pack(side='left')
        self.phone_url=tk.StringVar(value='Phone page: off')
        tk.Label(self.panel,textvariable=self.phone_url,bg='#101e2c',fg='#8ed6e6',anchor='w',wraplength=670).pack(fill='x')
        self.home=tk.StringVar(value='Launch HOME: waiting for autopilot GPS/arming')
        tk.Label(self.panel,textvariable=self.home,bg='#101e2c',fg='#8ed6e6',anchor='w').pack(fill='x',pady=2)
        self.label('Onboard AUTO: selectable 8–30 m height; S1 + 3 m loop; max 100 m from launch; RTL lands at HOME.',10,'#ffd58a')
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
        self.alert=tk.StringVar(value='No image assessment yet')
        self.alert_label=tk.Label(self.panel,textvariable=self.alert,bg='#23445d',fg='white',font=('Segoe UI',11,'bold'),anchor='w',padx=8,pady=6)
        self.alert_label.pack(fill='x',pady=4)
        row=tk.Frame(self.panel,bg='#101e2c');row.pack(fill='x',pady=3)
        ttk.Button(row,text='Select smoke model',command=self.choose_model).pack(side='left')
        ttk.Button(row,text='Review photos',command=self.choose_photos).pack(side='left',padx=8)
        ttk.Button(row,text='Attach operator video',command=self.attach_video).pack(side='left')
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
        self.image_results=[]
        location=self.registry.get('S1')
        entry={'time':datetime.now().astimezone().isoformat(timespec='seconds'),
               'sensor':'S1','event':'motion_detected','source':'ESP32_PIR_COM9',
               'latitude':location['latitude'],
               'longitude':location['longitude'],
               'location_source':location['source'],
               'flight_command_sent':False}
        try:
            with (HERE/'events.jsonl').open('a',encoding='utf-8') as output:
                output.write(json.dumps(entry,ensure_ascii=False)+'\n')
            self.log('S1: physical PIR motion alert saved in events.jsonl')
            if self.auto_s1.get():
                self.auto_s1.set(False)  # One alert per explicit enable; no repeated launches.
                if self.controller and not self.controller.simulation and self.connected:
                    try:
                        altitude=float(self.altitude.get());hold=int(self.hold_time.get());duration=int(self.camera_duration.get())
                        if not (8<=altitude<=30 and 0<=hold<=30 and 10<=duration<=300):raise ValueError()
                    except ValueError:
                        self.log('Set altitude 8–30 m, S1 hold 0–30 s and camera timer 10–300 s.');return
                    if self.timed_camera.get() and self.capture_hold.get():
                        self.log('Choose either offline SD timer or live Wi-Fi capture.');return
                    if self.timed_camera.get() and (not self.camera_url.get().strip() or not self.camera_key.get().strip()):
                        self.log('Offline camera requires camera URL and archive key.');return
                    self.offline_camera=self.timed_camera.get()
                    self.offline_url=self.camera_url.get().strip()
                    camera_url=self.camera_url.get().strip() if self.capture_hold.get() else None
                    if camera_url:
                        try:camera_url=normalize_camera_base(camera_url)
                        except ValueError as exc:
                            self.notify('review_required','Camera configuration invalid; no mission sent')
                            self.log(str(exc));return
                    if self.capture_hold.get() and not camera_url:
                        self.notify('review_required','Camera URL missing; no mission sent')
                        return
                    self.camera_job={'url':camera_url} if camera_url else None
                    self.camera_abort.clear()
                    self.controller.requests.put(('REAL_AUTO_S1',{
                        'target':(location['latitude'],location['longitude']),
                        'hold_seconds':hold if self.offline_camera else (18 if camera_url else 0),
                        'altitude_m':altitude}))
                    self.notify('dispatch','S1 motion alert: autonomous inspection requested')
                    self.log('S1: automatic mission requested; waiting for aircraft preflight checks.')
                else:self.log('S1: automatic mission unavailable without real COM11 connection.')
        except OSError as exc:self.log(f'Could not save S1 alert: {exc}')

    def label(self,text,size,color):
        tk.Label(self.panel,text=text,font=('Segoe UI',size),bg='#101e2c',fg=color,anchor='w').pack(fill='x',pady=4)

    def update_location(self):
        item=self.registry.get('S1')
        self.sensor_location.set(f"S1 registered location: {item['latitude']:.7f}, {item['longitude']:.7f} (operator supplied)")

    def start_phone(self):
        if self.portal:return
        self.portal=PhonePortal(self.registry,
            lambda sensor,item:self.events.put(('sensor_updated',(sensor,item))),
            lambda:not (self.busy or self.armed or self.auto_enabled), HERE/'captures',
            on_media=lambda path,media_type:self.events.put(('media_uploaded',(path,media_type))))
        try:
            url=self.portal.start()
            self.phone_url.set('Phone page (same Wi-Fi): '+url)
            self.log('Phone sensor page started. Open the displayed URL on the phone.')
        except OSError as exc:
            self.portal=None
            self.log(f'Phone page failed: {exc}')

    def notify(self,kind,message,media=None):
        item={'time':datetime.now().astimezone().isoformat(timespec='seconds'),
              'kind':kind,'sensor':'S1','message':message,'media':media or []}
        try:
            with (HERE/'notifications.jsonl').open('a',encoding='utf-8') as output:
                output.write(json.dumps(item,ensure_ascii=False)+'\n')
        except OSError as exc:
            self.log(f'Notification log write failed: {exc}')
        if self.portal:self.portal.publish(kind,message,media=media)
        self.alert.set(message)
        self.alert_label.configure(bg='#9e1d26' if kind=='possible_fire' else '#23445d')
        self.log(message)

    def save_camera_url(self):
        url=self.camera_url.get().strip()
        if url:
            try:url=normalize_camera_base(url)
            except ValueError as exc:self.log(str(exc));return
            self.camera_url.set(url)
        try:
            settings_path=HERE/'settings.json'
            try:settings=json.loads(settings_path.read_text(encoding='utf-8')) if settings_path.exists() else {}
            except (OSError,ValueError):settings={}
            settings['camera_url']=url
            settings['camera_key']=self.camera_key.get().strip()
            settings_path.write_text(json.dumps(settings),encoding='utf-8')
            self.log('Camera address saved for this laptop')
        except OSError as exc:self.log(f'Could not save camera address: {exc}')

    def arm_offline_camera(self):
        try:
            arm_timer(self.offline_url,self.camera_key.get().strip(),int(self.camera_duration.get()),3)
            self.events.put(('archive_status','Camera timer armed; photos will be stored during Wi-Fi loss'))
        except Exception as exc:
            self.events.put(('archive_status','Camera timer NOT armed: '+str(exc)))

    def sync_archive(self):
        if self.archive_syncing:return
        self.archive_syncing=True
        url=self.offline_url or self.camera_url.get().strip()
        key=self.camera_key.get().strip()
        threading.Thread(target=self.archive_worker,args=(url,key),daemon=True).start()

    def archive_worker(self,url,key):
        try:
            # The camera may regain Wi-Fi only after landing. Do not alter the mission.
            for attempt in range(24):
                try:
                    photos=sync_photos(url,key,HERE/'captures'/'camera_sd')
                    self.events.put(('archive_photos',photos))
                    return
                except (OSError,TimeoutError) as exc:
                    if attempt==23:raise exc
                    time.sleep(5)
        except Exception as exc:self.events.put(('archive_status','Camera photo sync unavailable: '+str(exc)))
        finally:self.events.put(('archive_done',None))

    def test_camera(self):
        if self.busy or self.armed:
            self.log('Camera test refused during an active aircraft mission.');return
        url=self.camera_url.get().strip()
        if not url:self.log('Enter the camera HTTP address first.');return
        try:url=normalize_camera_base(url)
        except ValueError as exc:self.log(str(exc));return
        self.camera_url.set(url)
        self.image_results=[]
        threading.Thread(target=self.camera_worker,args=(url,True),daemon=True).start()

    def camera_worker(self,url,test_only=False):
        if not test_only:
            time.sleep(3)
            if self.camera_abort.is_set():return
        try:
            photos=capture_photos(url,HERE/'captures',count=1 if test_only else 3)
            for path in photos:self.events.put(('media_uploaded',(path,'image/jpeg')))
        except Exception as exc:
            self.events.put(('camera_error','Photos unavailable: '+str(exc)))
            return
        if test_only or self.camera_abort.is_set():return
        try:
            path=record_video(url,HERE/'captures',duration=5)
            self.events.put(('media_uploaded',(path,'video/mp4')))
        except Exception as exc:
            self.events.put(('camera_error','Video unavailable: '+str(exc)))

    def choose_model(self):
        path=filedialog.askopenfilename(filetypes=[('PyTorch checkpoint','*.pt *.pth')])
        if path:
            self.checkpoint=Path(path)
            try:
                settings_path=HERE/'settings.json'
                try:settings=json.loads(settings_path.read_text(encoding='utf-8')) if settings_path.exists() else {}
                except (OSError,ValueError):settings={}
                settings['smoke_checkpoint']=str(self.checkpoint)
                settings_path.write_text(json.dumps(settings),encoding='utf-8')
            except OSError as exc:self.log(f'Could not save model selection: {exc}')
            self.log('Smoke model selected: '+self.checkpoint.name)

    def choose_photos(self):
        if not self.checkpoint or not self.checkpoint.is_file():
            self.log('Select the smoke checkpoint first.');return
        paths=filedialog.askopenfilenames(filetypes=[('Photos','*.jpg *.jpeg *.png')])
        if not paths:return
        self.alert.set('Analysing received photos...')
        threading.Thread(target=self.review_photos,args=(paths,self.checkpoint),daemon=True).start()

    def review_photos(self,paths,checkpoint):
        try:
            from smoke_review import classify_images, review_outcome
            captures=HERE/'captures';captures.mkdir(exist_ok=True)
            copied=[]
            for path in paths:
                target=captures/(uuid.uuid4().hex+Path(path).suffix.lower())
                shutil.copy2(path,target);copied.append(target)
            results=classify_images(copied,checkpoint)
            self.events.put(('photo_results',(results,review_outcome(results))))
        except Exception as exc:
            self.events.put(('photo_error',str(exc)))

    def review_uploaded_photo(self,path,checkpoint):
        try:
            from smoke_review import classify_images
            result=classify_images([path],checkpoint)[0]
            self.events.put(('uploaded_photo_result',result))
        except Exception as exc:
            self.events.put(('photo_error',str(exc)))

    def attach_video(self):
        path=filedialog.askopenfilename(filetypes=[('MP4 video','*.mp4')])
        if not path:return
        if Path(path).stat().st_size>100_000_000:
            self.log('Video exceeds 100 MB phone portal limit.');return
        captures=HERE/'captures';captures.mkdir(exist_ok=True)
        target=captures/(uuid.uuid4().hex+'.mp4')
        shutil.copy2(path,target)
        self.latest_video=target.name
        self.notify('video','Operator video available for review',[target.name])
        self.notify_combined_assessment()

    def notify_combined_assessment(self):
        if len(self.image_results)<2 or not self.latest_video:return
        from smoke_review import review_outcome
        outcome=review_outcome(self.image_results)
        names=[Path(item['file']).name for item in self.image_results]+[self.latest_video]
        message={'possible_fire':'POSSIBLE FIRE — inspect the images and video before reporting',
                 'no_smoke_detected':'No smoke detected in received images; inspect the video',
                 'review_required':'Mixed or uncertain images; inspect the video'}.get(outcome)
        self.notify(outcome,message,names)

    def resize(self,event):
        if event.widget is not self.root:return
        size=(max(event.width,1),max(event.height,1))
        self.photo=ImageTk.PhotoImage(ImageOps.fit(self.background,size))
        self.canvas.itemconfigure(self.bg_id,image=self.photo)
        self.canvas.coords(self.panel_id,max(22,event.width-732),22)
        self.canvas.configure(scrollregion=self.canvas.bbox('all'))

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
        self.camera_abort.set()
        self.sensor_stop.set()
        if self.portal:self.portal.stop()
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
            elif kind=='sensor_updated':
                self.update_location()
                self.log(f'{value[0]} location saved from phone; verify it on a map before flight.')
            elif kind=='media_uploaded':
                path,media_type=value
                if media_type.startswith('image/'):
                    self.log('Drone camera image received: '+path.name)
                    if self.checkpoint and self.checkpoint.is_file():
                        threading.Thread(target=self.review_uploaded_photo,args=(path,self.checkpoint),daemon=True).start()
                    else:self.notify('review_required','Image received; smoke model not selected',[path.name])
                else:
                    self.latest_video=path.name
                    self.notify('video','Drone camera video received for operator review',[path.name])
                    self.notify_combined_assessment()
            elif kind=='camera_error':
                self.notify('review_required','Camera capture incomplete; check the camera and Wi-Fi')
                self.log(value)
            elif kind=='archive_status':self.log(value)
            elif kind=='archive_done':self.archive_syncing=False
            elif kind=='archive_photos':
                self.log(f'Camera photo sync: {len(value)} new photo(s); saved in captures/camera_sd')
                for path in value:self.events.put(('media_uploaded',(path,'image/jpeg')))
            elif kind=='uploaded_photo_result':
                from smoke_review import review_outcome
                self.image_results.append(value)
                self.image_results=self.image_results[-12:]
                outcome=review_outcome(self.image_results)
                names=[Path(item['file']).name for item in self.image_results]
                if self.latest_video:names.append(self.latest_video)
                if outcome=='possible_fire':message='POSSIBLE FIRE — multiple images classified as smoke; operator review required'
                elif outcome=='no_smoke_detected':message='No smoke detected in received images'
                else:message='Image received; waiting for more evidence or operator review'
                self.notify(outcome,message,names)
            elif kind=='airborne':self.notify('launch',f'Drone airborne: {value:.1f} m above launch')
            elif kind=='sensor_arrival':
                self.notify('arrival','Drone reached S1; preparing inspection images')
                if self.camera_job:
                    url=self.camera_job['url']
                    self.camera_job=None
                    threading.Thread(target=self.camera_worker,args=(url,),daemon=True).start()
            elif kind=='mission_event':
                if value['event']=='real_mission_start':
                    self.image_results=[]
                    self.latest_video=None
                elif value['event']=='real_mission_end':
                    self.camera_abort.set()
                    self.notify('mission',f"Mission ended: {value.get('result','unknown')}; verify aircraft status")
                    if self.offline_camera and value.get('result')=='DISARMED_AFTER_RTL':self.sync_archive()
                    self.offline_camera=False
            elif kind=='photo_results':
                results,outcome=value
                names=[Path(item['file']).name for item in results]
                if self.latest_video:names.append(self.latest_video)
                if outcome=='possible_fire':message='POSSIBLE FIRE — two or more images classified as smoke; operator review required'
                elif outcome=='no_smoke_detected':message='No smoke detected in the reviewed images'
                else:message='Uncertain result — inspect the images manually'
                self.notify(outcome,message,names)
                for item in results:self.log(f"Image {Path(item['file']).name}: {item['prediction']}")
            elif kind=='photo_error':self.log('Photo analysis failed: '+value);self.alert.set('Image assessment unavailable')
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
            elif kind=='stage':
                self.phase.set('Mission: '+value);self.log('Mission: '+value)
                if value=='REAL MONITOR' and self.offline_camera:
                    threading.Thread(target=self.arm_offline_camera,daemon=True).start()
            elif kind=='stopped':
                self.camera_abort.set()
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

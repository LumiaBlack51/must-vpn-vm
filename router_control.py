"""Lifecycle owned by the unified local Router window, independent of legacy VM."""
import threading

import app
import routing


class Controller:
    def __init__(self, state, runner):
        self.state, self.runner = state, runner
        self.lock = threading.RLock()
        self.thread = None
        self.stop_event = threading.Event()
        self.reset_event = threading.Event()
        self.reset_available = False
        self.reset_error = ''
        self.restart_requested = False
        self.error = ''
        self.active_policy = None

    def active(self):
        return self.thread is not None and self.thread.is_alive()

    def status(self):
        with self.lock:
            active = self.active()
            stopping = active and self.stop_event.is_set()
            resetting = active and self.reset_event.is_set()
            ready = not (stopping or resetting) and routing.server_endpoint(self.state) is not None
            running = app.vm_running()
            phase = ('stopping' if stopping else 'resetting' if resetting else 'ready' if ready
                     else 'offline' if active and self.reset_available else 'starting' if active
                     else 'error' if self.error else 'stopped')
            return {'phase':phase, 'ready':ready, 'managed':active,
                    'can_reset':active and self.reset_available and running and not (stopping or resetting),
                    'error':self.error or self.reset_error, 'vm_running':running,
                    'web_enabled':bool(self.active_policy and routing.Policy(self.active_policy).web_enabled),
                    'restart_required':active and self.active_policy != routing.Policy.load(self.state).data}

    def start(self):
        with self.lock:
            if self.active(): return self.status()
            if routing.server_endpoint(self.state) is not None:
                raise ValueError('Router 已在终端运行，请先在该终端按 Ctrl+C 停止，再从此窗口启动。')
            if not (app.vm_state() / 'config.json').exists():
                raise ValueError('尚未配置 Router 虚拟机，请先按使用说明完成初始化。')
            self.error = ''; self.restart_requested = False
            self.stop_event = threading.Event()
            self.reset_event.clear()
            self.reset_available = False
            self.reset_error = ''
            self.active_policy = routing.Policy.load(self.state).data
            self.thread = threading.Thread(target=self._run, name='router-vpn', daemon=False)
            self.thread.start()
            return self.status()

    def stop(self, restart=False):
        with self.lock:
            if not self.active():
                if restart: return self.start()
                return self.status()
            if restart and self.reset_event.is_set():
                raise ValueError('请等待 VPN 重置完成后再应用设置。')
            self.restart_requested = restart
            self.stop_event.set()
            return self.status()

    def reset(self):
        with self.lock:
            if self.reset_event.is_set(): return self.status()
            if not self.status()['can_reset']:
                raise ValueError('VPN 重置需要由此窗口管理的虚拟机已在运行。')
            self.reset_error = ''
            self.reset_event.set()
            return self.status()

    def _reset_status(self, error=''):
        with self.lock:
            self.reset_available = True
            self.reset_error = error
            self.reset_event.clear()

    def _run(self):
        while True:
            failure = ''
            try: self.runner(self.stop_event, self.reset_event, self._reset_status)
            except app.ServiceStopped: pass
            except Exception as error: failure = str(error) or type(error).__name__
            with self.lock:
                self.error = failure
                self.reset_event.clear()
                self.reset_available = False
                self.reset_error = ''
                if self.restart_requested and not failure:
                    self.restart_requested = False
                    self.stop_event = threading.Event()
                    self.active_policy = routing.Policy.load(self.state).data
                    continue
                self.thread = None
                return

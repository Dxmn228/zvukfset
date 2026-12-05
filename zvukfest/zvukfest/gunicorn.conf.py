"""Bounded concurrency for the small hosting container; logs go to Netrun."""
import os

bind = '0.0.0.0:8000'
workers = int(os.environ.get('WEB_WORKERS', '2'))
threads = int(os.environ.get('WEB_THREADS', '4'))
if workers < 1 or threads < 1:
    raise ValueError('WEB_WORKERS and WEB_THREADS must be positive')
worker_class = 'gthread'
timeout = 30
graceful_timeout = 30
keepalive = 5
# Docker provides /dev/shm; avoid disk IO for worker heartbeat files.
worker_tmp_dir = '/dev/shm'
accesslog = '-'
errorlog = '-'
loglevel = 'info'
capture_output = True
# No query string, cookies, authorization headers or request bodies.
access_log_format = '%(t)s pid=%(p)s %(m)s %(U)s status=%(s)s bytes=%(B)s duration_us=%(D)s'

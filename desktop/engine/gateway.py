"""One user-configured endpoint. No telemetry, proxies, redirects or remote SDKs."""
import base64
import ctypes as c
import http.client
import json
import re
import ssl
from streaming import StreamUnsupported, check_stop, effort_fields, read_stream, reject
from urllib.parse import urlsplit, urlencode


class Blob(c.Structure):
    _fields_ = [('size', c.c_uint32), ('ptr', c.c_void_p)]


def protect(value, decrypt=False):
    if not value:
        return ''
    raw = base64.b64decode(value) if decrypt else value.encode()
    buf = c.create_string_buffer(raw)
    source = Blob(len(raw), c.addressof(buf))
    output = Blob()
    api = c.windll.crypt32
    operation = api.CryptUnprotectData if decrypt else api.CryptProtectData
    if not operation(c.byref(source), None, None, None, None, 1, c.byref(output)):
        raise ValueError("当前 Windows 账户无法读写密钥，请重新设置")
    try:
        data = c.string_at(output.ptr, output.size)
        return data.decode() if decrypt else base64.b64encode(data).decode()
    finally:
        c.memset(output.ptr, 0, output.size)
        c.windll.kernel32.LocalFree(c.c_void_p(output.ptr))


def address(url):
    parts = urlsplit(url.strip())
    if not parts.hostname or '@' in parts.netloc or parts.query or parts.fragment or '\\' in url or any(c.isspace() for c in url.strip()):
        raise ValueError('请填写 API 根地址，不包含凭据、查询参数或片段')
    if parts.scheme != 'https' and not (parts.scheme == 'http' and parts.hostname in ('localhost','127.0.0.1','::1')):
        raise ValueError('远程 API 需要 HTTPS，本机服务可使用 HTTP')
    path = re.sub(r'/(chat/completions|responses|messages|models)$', '', parts.path.rstrip('/'))
    if not path:
        path = '/v1'
    return parts._replace(path=path).geturl()


class Gateway:
    def __init__(self, config):
        self.url = urlsplit(address(config['base']))
        self.protocol = config['protocol']
        self.key = protect(config['secret'], True)
        self.model = config.get('model','').strip()

        self.effort = config.get('effort','medium')
        self.streaming = config.get('stream',True)
        self.max_tokens = int(config.get('output_tokens',32768) or 32768)
        self.output = lambda text: None
        self.on_status = lambda state: None

    def request(self, route, payload=None):
        headers = {'Accept':'application/json', 'Content-Type':'application/json'}
        streaming = bool(payload and payload.get('stream'))
        if streaming:
            headers['Accept']='text/event-stream, application/json'
        if self.protocol == 'messages':
            headers['anthropic-version'] = '2023-06-01'
            if self.key:
                headers['x-api-key'] = self.key
        elif self.key:
            headers['Authorization'] = 'Bearer ' + self.key
        conn = (http.client.HTTPSConnection(self.url.hostname, self.url.port, timeout=150,
                context=ssl.create_default_context()) if self.url.scheme=='https'
                else http.client.HTTPConnection(self.url.hostname,self.url.port,timeout=150))
        try:
            conn.request('POST' if payload else 'GET', self.url.path+'/'+route,
                         json.dumps(payload).encode() if payload else None, headers)
            res = conn.getresponse()
            if not 200 <= res.status < 300:
                reject(res.status,res,streaming)
            if streaming and 'text/event-stream' in (res.getheader('Content-Type') or '').lower():
                self.on_status('connected')
                return read_stream(res,self.protocol,self.output)
            if streaming:
                self.on_status('buffered')
            body = json.loads(res.read(16*1024*1024))
            if not isinstance(body,dict) or body.get('error'):
                raise ValueError('API 返回错误，请检查协议或模型')
            return body
        except (http.client.HTTPException,OSError,UnicodeError,json.JSONDecodeError,KeyError,AttributeError,TypeError) as e:
            raise ValueError('连接或响应异常 · '+type(e).__name__) from None
        finally:
            conn.close()

    def models(self):
        ids=set()
        cursor=''
        for _ in range(100):
            result=self.request('models'+cursor)
            data=result.get('data',[])
            for item in data:
                if isinstance(item,dict) and isinstance(item.get('id'),str):
                    ids.add(item['id'])
            if not result.get('has_more'):
                break
            last=result.get('last_id') or (data and data[-1].get('id'))
            if not last:
                raise ValueError('模型分页缺少游标')
            param='after_id' if self.protocol=='messages' else 'after'
            nxt='?'+urlencode({param:last})
            if nxt==cursor:
                raise ValueError('服务返回重复分页')
            cursor=nxt
        if not ids:
            raise ValueError('服务未返回模型列表，可以手动填写模型 ID')
        return sorted(ids,key=str.casefold)

    def ask(self,prompt):
        if not self.model:
            raise ValueError('请先在设置中选择模型')
        data={'model':self.model}
        if self.protocol=='responses':
            data.update(input=prompt,store=False)
        else:
            data['messages']=prompt if isinstance(prompt,list) else [{'role':'user','content':prompt}]
            if self.protocol=='messages':
                data['max_tokens']=self.max_tokens
        if self.protocol == 'responses':
            data.setdefault('max_output_tokens',self.max_tokens)
        data.update(effort_fields(self.protocol,self.model,self.effort))
        if self.streaming:
            data['stream']=True
        try:
            result=self.request(self.protocol,data)
        except StreamUnsupported:
            self.streaming=False
            self.on_status('buffered')
            data.pop('stream')
            result=self.request(self.protocol,data)
        if isinstance(result,str):
            if not result.strip():
                raise ValueError('模型返回空文本')
            return result.strip()
        try:
            if self.protocol=='chat/completions':
                check_stop(result['choices'][0].get('finish_reason'))
                content=result['choices'][0]['message']['content']
            elif self.protocol=='messages':
                check_stop(result.get('stop_reason'))
                content=result['content']
            else:
                check_stop((result.get('incomplete_details') or {}).get('reason'))
                check_stop(result.get('status'))
                content=result.get('output_text') or [s for block in result['output']
                         if block.get('type')=='message' for s in block['content']]
            if isinstance(content,list):
                content=''.join(x.get('text','') for x in content if x.get('type') in ('text','output_text'))
            if not content or not content.strip():
                raise ValueError('模型返回空文本')
            self.output(content)
            return content.strip()
        except (KeyError,TypeError,IndexError,AttributeError):
            raise ValueError('响应结构与当前接口不匹配') from None

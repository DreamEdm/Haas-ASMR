"""Decode only final-answer text. Never forward thought blocks or server error bodies."""
import json

class LimitError(ValueError):
    """A smaller translation request may fit."""

class StreamUnsupported(ValueError):
    pass

EFFORTS=('low','medium','high')

def migrate_effort(value):
    if value in EFFORTS:
        return value
    if value in ('none','minimal'):
        return 'low'
    return 'high' if value in ('xhigh','max','ultra') else 'medium'

def effort_fields(protocol, model, level):
    if level not in EFFORTS:
        raise ValueError('请选择低、中或高思考等级')
    if protocol == 'responses':
        return {'reasoning': {'effort':level}}
    if protocol == 'messages':
        return {'thinking': {'type':'adaptive' if 'claude' in model.lower() else 'enabled'},
                'output_config': {'effort':level}}
    fields={'reasoning_effort':level}
    if 'deepseek' in model.lower():
        fields['thinking']={'type':'enabled'}
    return fields

class ContextLimit(LimitError):
    """The input itself cannot fit, even before generating a response."""

def check_stop(reason):
    if reason in ('model_context_window_exceeded','context_length_exceeded'):
        raise ContextLimit('接口上下文不足')
    if reason in ('max_tokens','length','max_output_tokens'):
        raise LimitError('模型输出被截断或上下文已满')
    if reason in ('content_filter','refusal','safety'):
        raise ValueError('模型拒绝输出或触发内容过滤')
    if reason not in (None,'stop','end_turn','stop_sequence','completed'):
        raise ValueError('模型未正常完成文本输出')

def events(response):
    data = []
    size = 0
    while True:
        line = response.readline(4*1024*1024)
        size += len(line)
        if size > 4*1024*1024:
            raise ValueError('单个流事件过大')
        if not line or not line.rstrip(b'\r\n'):
            if data:
                yield b'\n'.join(data).decode('utf-8')
            if not line:
                return
            data, size = [], 0
        elif line.startswith(b'data:'):
            data.append(line[5:].strip())

def read_stream(response, protocol, output):
    parts = []
    complete = False
    length = 0
    for raw in events(response):
        if raw == '[DONE]':
            if protocol == 'chat/completions':
                complete = True
            break
        event = json.loads(raw)
        kind = event.get('type')
        if event.get('error') or kind in ('error','response.failed','response.cancelled'):
            raise ValueError('接口在流式输出期间报告错误')
        delta = ''
        if protocol == 'chat/completions':
            for choice in event.get('choices',[]):
                if choice.get('index',0) != 0:
                    continue
                check_stop(choice.get('finish_reason'))
                delta = (choice.get('delta') or {}).get('content') or ''
                complete = bool(choice.get('finish_reason')) or complete
        elif protocol == 'responses':
            if kind == 'response.output_text.delta':
                delta = event['delta']
            elif kind == 'response.completed':
                check_stop(event.get('response',{}).get('status'))
                complete = True
            elif kind == 'response.incomplete':
                check_stop((event['response'].get('incomplete_details') or {}).get('reason'))
                raise ValueError('Responses 输出未完成')
            elif kind == 'response.refusal.delta':
                check_stop('refusal')
        else:
            block = event.get('content_block',{})
            if kind == 'content_block_start' and block.get('type') == 'text':
                delta = block.get('text','')
            elif kind == 'content_block_delta' and event['delta'].get('type') == 'text_delta':
                delta = event['delta']['text']
            elif kind == 'message_delta':
                check_stop(event['delta'].get('stop_reason'))
            elif kind == 'message_stop':
                complete = True
        if delta:
            if not isinstance(delta,str):
                raise ValueError('流式文本格式异常')
            length += len(delta)
            if length > 16*1024*1024:
                raise ValueError('返回文本过大')
            parts.append(delta)
            output(delta)
        if complete:
            break
    if not complete:
        raise ValueError('流式连接提前中断，未收到结束标记')
    return ''.join(parts)

def reject(status, response, streaming):
    # Inspect a bounded prefix to classify errors. Never log or echo it.
    if status in (400,413,422):
        msg = response.read(8192).decode('utf-8','ignore').lower()
        if status == 413 or any(x in msg for x in ('context_length_exceeded','context window','maximum context','context length','too many tokens','prompt is too long','上下文长度超限')):
            raise ContextLimit('接口上下文不足，请缩小输入')
        if streaming and 'stream' in msg and any(x in msg for x in ('unsupported','not support','not allowed','must be false','不支持')):
            raise StreamUnsupported()
    tips={400:'参数被拒绝，请检查协议、模型及思考等级',401:'检查密钥',403:'无访问权限',
          404:'检查地址或手动填写模型 ID',422:'模型不接受当前参数，请检查思考等级',429:'服务限流，请稍后重试'}
    raise ValueError(f'API HTTP {status} · '+tips.get(status,'请检查接口和模型'))


"""Local Anthropic SSE fixture from the L1 CPU transport tests."""
import http.server
import json


class API(http.server.BaseHTTPRequestHandler):
    mode = 'success'

    def log_message(self, *args):
        pass

    def do_GET(self):
        body = json.dumps({'data': [{'id': 'Qwen3.8-27B'}]}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        p = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if 'count_tokens' in self.path:
            body=b'{"input_tokens":100}'
            self.send_response(200); self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(body))); self.end_headers();self.wfile.write(body)
            return
        block = self.response_block(p)
        if block is None:
            return
        reason = 'tool_use' if block['type'] == 'tool_use' else 'end_turn'
        self.send_model_message(p, block, reason)

    def response_block(self, p):
        seen = any(isinstance(m.get('content'), list) and
                   any(isinstance(c,dict) and c.get('type')=='tool_result' for c in m['content'])
                   for m in p.get('messages',[]))
        if seen:
            block={'type':'text','text':'Infrastructure test complete.'}
        else:
            if API.mode=='success':
                command="printf '#!/bin/sh\\npython3 -m http.server 3000\\n' > /workspace/start.sh; printf '<h1>fixture</h1>' > /workspace/index.html"
            else:
                command='echo infrastructure-fixture > /workspace/partial.txt; sleep 300'
            block={'type':'tool_use','id':'toolu_fixture_1','name':'Bash','input':{'command':command,'description':'Infrastructure test fixture'}}
        return block

    def send_model_message(self, p, block, reason):
        message={'id':'msg_' + block.get('id', 'fixture_text'),'type':'message','role':'assistant','model':p['model'],
                 'content':[block],'stop_reason':reason,'stop_sequence':None,
                 'usage':{'input_tokens':100,'output_tokens':20}}
        if not p.get('stream'):
            body=json.dumps(message).encode();self.send_response(200)
            self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)))
            self.end_headers();self.wfile.write(body);return
        self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers()
        def event(kind, data):
            self.wfile.write(('event: '+kind+'\ndata: '+json.dumps({'type':kind,**data})+'\n\n').encode())
            self.wfile.flush()
        start={**message,'content':[],'stop_reason':None,'usage':{'input_tokens':100,'output_tokens':1}}
        event('message_start',{'message':start})
        if block['type']=='tool_use':
            event('content_block_start',{'index':0,'content_block':{**block,'input':{}}})
            event('content_block_delta',{'index':0,'delta':{'type':'input_json_delta','partial_json':json.dumps(block['input'])}})
        else:
            event('content_block_start',{'index':0,'content_block':{'type':'text','text':''}})
            event('content_block_delta',{'index':0,'delta':{'type':'text_delta','text':block['text']}})
        event('content_block_stop',{'index':0})
        event('message_delta',{'delta':{'stop_reason':reason,'stop_sequence':None},'usage':{'output_tokens':20}})
        event('message_stop',{})

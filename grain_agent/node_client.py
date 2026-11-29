"""Paired node client for the Streamlit version pinned in requirements.txt."""
import json
from urllib.parse import urlsplit, urlunsplit
from urllib.request import getproxies
from uuid import uuid4

import certifi
import httpx
import websocket
from streamlit.proto.BackMsg_pb2 import BackMsg
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg


class NodeSession:
    def __init__(self, base, token):
        url=urlsplit(base)
        if url.scheme!="https" or url.username or url.password or url.fragment or url.query:
            raise ValueError("节点需要 HTTPS 应用地址。")
        origin=urlunsplit(("https",url.netloc,"","",""))
        endpoint=base.rstrip("/")+"/"
        with httpx.Client(timeout=18,follow_redirects=True) as browser:
            browser.get(origin+"/").raise_for_status()
            browser.get(endpoint).raise_for_status()
            cookie=browser.build_request("GET",endpoint+"_stcore/stream").headers.get("cookie","")
        proxy=urlsplit(getproxies().get("https",""))
        self.ws=websocket.create_connection("wss://"+url.netloc+url.path.rstrip("/")+"/_stcore/stream",
            subprotocols=["streamlit"],origin=origin,cookie=cookie,timeout=45,
            sslopt={"ca_certs":certifi.where()},http_proxy_host=proxy.hostname,http_proxy_port=proxy.port)
        self.token=token
        self.fields={}
        try:
            self.exchange()
            if set(self.fields)!={"node_auth","node_request"}:
                raise ValueError("网页版尚未就绪。")
        except Exception:
            self.close()
            raise

    def close(self):
        self.ws.close()

    def exchange(self,op=None,body=None):
        back=BackMsg()
        rerun=back.rerun_script
        rerun.query_string="node=1"
        seq=uuid4().hex
        if op:
            for field,value in [("node_auth",self.token),("node_request",json.dumps({"op":op,"body":body,"seq":seq},ensure_ascii=False))]:
                w=rerun.widget_states.widgets.add()
                w.id=self.fields[field]
                w.string_value=value
        self.ws.send_binary(back.SerializeToString())
        reply=None
        while True:
            raw=self.ws.recv()
            if not raw:
                raise ConnectionError("网页会话已关闭。")
            msg=ForwardMsg.FromString(raw)
            if msg.HasField("delta") and msg.delta.HasField("new_element"):
                element=msg.delta.new_element
                kind=element.WhichOneof("type")
                if kind in ("text_input","text_area"):
                    widget=getattr(element,kind)
                    for field in ("node_auth","node_request"):
                        if widget.id.endswith("-"+field):
                            self.fields[field]=widget.id
                elif kind=="text":
                    reply=json.loads(element.text.body)
            if msg.HasField("script_finished"):
                break
        if op:
            if not reply or reply.get("seq")!=seq:
                raise ValueError("节点认证或网页会话失败。")
            return reply["result"]

"""Native Gemini REST adapter; existing orchestration owns tools and budgets."""
import json,re
import httpx
from app.providers.base_provider import LLMProvider,Completion,Usage,StreamChunk,ProviderError
from app.providers.http_provider import check_status,sse_json


def check_gemini_status(response):
    # Exhausted free quota must stop, not retry into another provider.
    if response.status_code==429:raise ProviderError('rate_limit',False)
    check_status(response)


class GeminiProvider(LLMProvider):
    def __init__(self,config,transport=None):self.config,self.transport=config,transport

    def _client(self):
        return httpx.AsyncClient(base_url=self.config.GEMINI_API_BASE_URL.rstrip('/')+'/',
            headers={'x-goog-api-key':self.config.GEMINI_API_KEY},timeout=self.config.LLM_ATTEMPT_TIMEOUT_SECONDS,
            transport=self.transport,trust_env=False,follow_redirects=False)

    def _path(self,target,stream=False):
        if target.provider!='gemini' or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,99}',target.model):
            raise ProviderError('invalid_configuration')
        return 'models/'+target.model+(':streamGenerateContent?alt=sse' if stream else ':generateContent')

    def _body(self,target,messages,temperature,max_tokens,tools=None):
        self._path(target)
        if not isinstance(max_tokens,int) or max_tokens<1:raise ProviderError('invalid_configuration')
        contents=[];system=[]
        for message in messages:
            role,text=message.get('role'),message.get('content')
            if not isinstance(text,str):raise ProviderError('invalid_request')
            if role=='system':system.append(text)
            elif role in {'user','assistant'}:contents.append({'role':'model' if role=='assistant' else 'user','parts':[{'text':text}]})
            else:raise ProviderError('invalid_request')
        if not contents:raise ProviderError('invalid_request')
        generation={'temperature':temperature,'maxOutputTokens':min(max_tokens,self.config.LLM_MAX_OUTPUT_TOKENS),'candidateCount':1}
        if target.model.startswith('gemini-3'):generation['thinkingConfig']={'thinkingLevel':self.config.GEMINI_THINKING_LEVEL,'includeThoughts':False}
        body={'contents':contents,'generationConfig':generation}
        if system:body['systemInstruction']={'parts':[{'text':'\n\n'.join(system)}]}
        if tools:
            try:
                functions=[{'name':tool['function']['name'],'description':tool['function'].get('description',''),
                    'parameters':tool['function']['parameters']} for tool in tools]
            except (KeyError,TypeError):raise ProviderError('invalid_tool_schema') from None
            body.update(tools=[{'functionDeclarations':functions}],toolConfig={'functionCallingConfig':{'mode':'AUTO'}})
        elif self.config.GEMINI_JSON_OUTPUT:
            generation['responseMimeType']='application/json'
            if self.config.GEMINI_RESPONSE_SCHEMA:generation['responseJsonSchema']=self.config.GEMINI_RESPONSE_SCHEMA
        return body

    @staticmethod
    def _usage(value):
        value=value or {}
        def number(key):
            n=value.get(key)
            return n if type(n) is int and n>=0 else None
        output=number('candidatesTokenCount');thinking=number('thoughtsTokenCount')
        return Usage(number('promptTokenCount'),None if output is None else output+(thinking or 0))

    @staticmethod
    def _decode(value,final=False):
        try:
            if not isinstance(value,dict):raise ValueError()
            if value.get('error'):
                raise ProviderError('rate_limit' if value['error'].get('code')==429 else 'stream_error',False)
            if (value.get('promptFeedback') or {}).get('blockReason'):raise ProviderError('safety_blocked')
            candidates=value.get('candidates') or []
            if not candidates:
                if final:raise ProviderError('empty_response')
                return '',None,None
            candidate=candidates[0];finish=candidate.get('finishReason')
            if finish and finish not in {'STOP','FINISH_REASON_UNSPECIFIED'}:
                raise ProviderError('output_limit' if finish=='MAX_TOKENS' else 'safety_or_generation_blocked')
            parts=(candidate.get('content') or {}).get('parts') or []
            text=''.join(part['text'] for part in parts if not part.get('thought') and isinstance(part.get('text'),str))
            call=next((part['functionCall'] for part in parts if part.get('functionCall')),None)
            selected=None
            if call:
                if not isinstance(call.get('name'),str) or not isinstance(call.get('args'),dict):raise ProviderError('invalid_tool_arguments')
                selected=(call['name'],call['args'])
            if final and (finish!='STOP' or not (text or selected)):raise ProviderError('incomplete_response')
            return text,selected,finish
        except (ValueError,KeyError,TypeError,AttributeError):raise ProviderError('invalid_response') from None

    async def complete(self,target,messages,*,temperature,max_tokens,tools=None):
        body=self._body(target,messages,temperature,max_tokens,tools)
        async with self._client() as client:
            response=await client.post(self._path(target),json=body);check_gemini_status(response)
            try:value=response.json()
            except ValueError:raise ProviderError('invalid_response') from None
        text,selected,_=self._decode(value,final=True)
        return Completion(text,selected,self._usage(value.get('usageMetadata')))

    async def stream(self,target,messages,*,temperature,max_tokens):
        body=self._body(target,messages,temperature,max_tokens);usage=Usage();finished=False
        async with self._client() as client:
            async with client.stream('POST',self._path(target,True),json=body) as response:
                check_gemini_status(response)
                try:
                    async for event in sse_json(response):
                        text,_,reason=self._decode(event)
                        if event.get('usageMetadata') is not None:usage=self._usage(event['usageMetadata'])
                        if text:yield StreamChunk(text=text)
                        finished=finished or reason=='STOP'
                except (ValueError,KeyError,TypeError,AttributeError):raise ProviderError('invalid_response') from None
        if not finished:raise ProviderError('incomplete_stream',True)
        yield StreamChunk(usage=usage,finished=True)

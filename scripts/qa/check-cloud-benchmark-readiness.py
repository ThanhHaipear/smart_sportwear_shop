"""Configuration-only check. Never sends requests or verifies keys remotely."""
import argparse
import json
from pathlib import Path
import sys


def readiness(config):
    provider=(config.LLM_FAST_PROVIDER or config.MODEL_PROVIDER).strip().lower()
    model=(config.LLM_FAST_MODEL or config.MODEL_NAME).strip()
    key={'openai':config.OPENAI_API_KEY,'anthropic':config.ANTHROPIC_API_KEY}.get(provider,'')
    supported=provider in {'openai','anthropic'}
    ready=supported and bool(model) and bool(key.strip())
    return {'status':'configuration_present_not_verified' if ready else 'blocked_configuration',
            'provider':provider,'model':model,'supported_by_current_adapter':supported,
            'credential_present':bool(key.strip()),'external_generation_enabled':config.LLM_EXTERNAL_ENABLED,
            'remote_key_validity':'not_checked','network_requests':0,'inference_requests':0,
            'cloud_latency_ms':None,'token_usage':None,'cost_usd':None,
            'reason':'Actual inference requires authorized destination/payload and a valid key; this check makes no inference calls',
            'planned_payload':'Synthetic QA questions and public product context; exclude customer data, orders, tokens and secrets',
            'benchmark_script':'scripts/qa/benchmark-chatbot-graph.py',
            'measurement_gaps':['Measure SSE TTFT separately','Configure pricing before reporting cost','Review generated answers against grounded facts']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'chatbot-service'))
    from app.config.settings import settings
    result=readiness(settings)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result))


if __name__=='__main__':main()

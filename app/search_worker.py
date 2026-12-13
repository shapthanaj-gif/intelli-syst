"""Isolated DDGS call: parent owns deadline and process lifetime."""
import json
import sys

def main():
    from ddgs import DDGS
    from ddgs.exceptions import DDGSException
    try:
        with DDGS(timeout=12) as d:
            hits=list(d.text(sys.argv[1],max_results=5))
    except DDGSException as exc:
        if str(exc).strip().lower().rstrip('.')=='no results found':
            print("DDGS: no results found",file=sys.stderr)
            hits=[]
        else:
            raise
    print(json.dumps(hits,ensure_ascii=True))

if __name__=='__main__':
    main()

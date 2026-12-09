"""Apply the character-reference stages to an exported Studio workflow without replacing its other nodes."""
import argparse
import copy
import json
from pathlib import Path
import sys
import uuid


STUDIO = "studioDailySc001"
DIRECTOR = "Prompt Engineer Agent"
VIDEO_QUOTE = "Quote the portrait generation"
VIDEO_RECEIPT = "Save the Higgsfield job ID"
ROUTER = "Which character reference step?"
INVALID = "Unexpected character reference step"
CLAIM = "Claim one production task"
STAGES = (
    ("sheetQuote", "Quote the GPT Image 2.6 character sheet", "estimate_image_cost",
     "Record the character sheet quote", "quoted"),
    ("sheetSubmit", "Generate the GPT Image 2.6 character sheet", "generate_image",
     "Save the character sheet job", "submitted"),
    ("sheetPoll", "Check the character sheet job", "jobs_wait",
     "Prepare the portrait reference from the sheet", "polled"),
    ("sheetUpload", "Request a portrait upload URL", "media_upload",
     "Upload the portrait reference", "uploaded"),
    ("sheetConfirm", "Confirm the portrait with Higgsfield", "media_confirm",
     "Save the confirmed portrait reference", "confirmed"),
)


def link(name):
    return {"node":name, "index":0, "type":"main"}


def node_id(name):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"n8n/{STUDIO}/character-reference/{name}"))


def make_nodes(nodes):
    mcp = nodes[VIDEO_QUOTE]
    http = nodes[DIRECTOR]
    if mcp["type"] != "@n8n/n8n-nodes-langchain.mcpClient" or http["type"] != "n8n-nodes-base.httpRequest":
        raise ValueError("The Studio MCP or prompt director node type changed.")
    if not http["parameters"]["url"].endswith("/prompt-engineer"):
        raise ValueError("The prompt director has a different worker URL.")
    if not mcp.get("credentials"):
        raise ValueError("The Studio quote node needs its Higgsfield credential.")
    kinds = ["video", *(s[0] for s in STAGES), "wait"]
    outputs = dict(zip(kinds, range(len(kinds))))
    expression = "={{ (" + json.dumps(outputs) + ")[$json.kind] ?? 7 }}"
    new = [{"id":node_id(ROUTER), "name":ROUTER, "position":[3824,-528],
            "type":"n8n-nodes-base.switch", "typeVersion":3.2,
            "parameters":{"mode":"expression", "numberOutputs":8, "output":expression}}]
    for index, (_, provider, tool, worker, endpoint) in enumerate(STAGES):
        y = -1264 + index * 256
        params = copy.deepcopy(mcp["parameters"])
        params["tool"] = {"__rl":True,"mode":"id","value":tool}
        params.update(inputMode="json",jsonInput="={{ $json.args }}")
        new.append({"id":node_id(provider),"name":provider,"position":[4112,y],"type":mcp["type"],
                    "typeVersion":mcp["typeVersion"],"parameters":params,"credentials":copy.deepcopy(mcp["credentials"])})
        params = copy.deepcopy(http["parameters"])
        params["url"] = params["url"].removesuffix("/prompt-engineer")+"/character/"+endpoint
        params["jsonBody"] = ("={{ {clip:$('"+CLAIM+"').item.json.clip,lease:$('"+CLAIM+
                              "').item.json.lease,result:$json} }}")
        new.append({"id":node_id(worker),"name":worker,"position":[4416,y],"type":http["type"],
                    "typeVersion":http["typeVersion"],"parameters":params})
        if http.get("credentials"):
            new[-1]["credentials"] = copy.deepcopy(http["credentials"])
    new.append({"id":node_id(INVALID), "name":INVALID, "position":[4112,240],
                "type":"n8n-nodes-base.stopAndError", "typeVersion":1,
                "parameters":{"errorMessage":"={{ 'Unexpected Studio character reference step: ' + String($json.kind) }}"}})
    return new


def patch(workflow):
    """Return n8n MCP-compatible update operations while patching this in-memory graph."""
    if workflow.get("id") != STUDIO:
        raise ValueError("Input is not the seven-app Studio workflow.")
    graph = workflow["connections"]
    nodes = {n["name"]:n for n in workflow["nodes"]}
    if len(nodes) != len(workflow["nodes"]) or not {DIRECTOR, VIDEO_QUOTE, VIDEO_RECEIPT, CLAIM} <= nodes.keys():
        raise ValueError("The saved Studio anchors have changed.")
    options = make_nodes(nodes)
    complete = graph[VIDEO_RECEIPT]["main"][0]
    if not complete or any(e["type"] != "main" for e in complete):
        raise ValueError("The existing production completion branch is missing.")
    incoming = graph[DIRECTOR]["main"][0]
    outgoing = {ROUTER:{"main":[[link(VIDEO_QUOTE)], *[[link(s[1])] for s in STAGES],
                                    copy.deepcopy(complete), [link(INVALID)]]}}
    for _, provider, _, worker, _ in STAGES:
        outgoing[provider] = {"main":[[link(worker)]]}
        outgoing[worker] = {"main":[[link(ROUTER)]]}
    existing = [n for n in options if n["name"] in nodes]
    if existing:
        if (len(existing) == len(options)
                and all(all(nodes[n["name"]].get(key) == n.get(key)
                            for key in ("id", "type", "parameters", "credentials")) for n in options)
                and incoming.count(link(ROUTER)) == 1 and link(VIDEO_QUOTE) not in incoming
                and all(graph.get(name) == wires for name,wires in outgoing.items())):
            return []
        raise ValueError("Conflicting or partial character-reference stages. Existing edits were preserved.")
    if incoming.count(link(VIDEO_QUOTE)) != 1:
        raise ValueError("Expected one existing prompt director to video quote connection.")
    if {n["id"] for n in options} & {n.get("id") for n in nodes.values()}:
        raise ValueError("A character-reference node ID is already in use under another name.")
    operations = [{"type":"addNode","node":copy.deepcopy(n)} for n in options]
    operations.append({"type":"removeConnection","source":DIRECTOR,"target":VIDEO_QUOTE})
    operations.append({"type":"addConnection","source":DIRECTOR,"target":ROUTER})
    for name,wires in outgoing.items():
        for index, output in enumerate(wires["main"]):
            for edge in output:
                operations.append({"type":"addConnection","source":name,"sourceIndex":index,
                                   "target":edge["node"],"targetIndex":edge["index"]})
    workflow["nodes"].extend(options)
    incoming[incoming.index(link(VIDEO_QUOTE))] = link(ROUTER)
    graph.update(outgoing)
    return operations


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="A single workflow/export, or - to read that JSON on stdin")
    parser.add_argument("output", type=Path, help="The patched file or operation list")
    parser.add_argument("--operations", action="store_true", help="Write update_workflow operations only")
    args = parser.parse_args()
    source = sys.stdin.buffer.read() if str(args.input) == "-" else args.input.read_bytes()
    data = json.loads(source)
    workflow = data[0] if isinstance(data, list) and len(data) == 1 else data
    if not isinstance(workflow, dict):
        parser.error("Provide one Studio workflow.")
    ops = patch(workflow)
    body = json.dumps(ops if args.operations else data, indent=2, ensure_ascii=False)
    newline = "\r\n" if b"\r\n" in source else "\n"
    result = (body + ("\n" if source.endswith(b"\n") else "")).replace("\n",newline).encode("utf-8")
    if args.input.resolve() == args.output.resolve() and args.operations:
        parser.error("Write operations to their own file.")
    target = args.output.with_suffix(args.output.suffix+".tmp")
    target.write_bytes(result)
    target.replace(args.output)
    print(f"{len(ops)} operations; {len(workflow['nodes'])} Studio nodes", file=sys.stderr)


if __name__ == "__main__":
    main()

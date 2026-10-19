#!/usr/bin/env python3
"""A bounded, read-only McDonald's meal migration planner. Python 3.9+."""
import argparse
import copy
import datetime as dt
from decimal import Decimal, InvalidOperation
import itertools
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import urllib.error
import urllib.request

ALLOWED = frozenset({"now-time-info", "query-nearby-stores", "query-meals", "query-meal-detail", "calculate-price"})
ENDPOINT = "https://mcp.mcd.cn"
UTC8 = dt.timezone(dt.timedelta(hours=8))


class PlanError(Exception):
    pass


def now():
    return dt.datetime.now(UTC8).isoformat(timespec="seconds")


def norm(text):
    return re.sub(r"\s+", "", str(text)).casefold()


def yuan_to_fen(value):
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or amount < 0 or amount * 100 != (amount * 100).to_integral_value():
            raise ValueError()
        return int(amount * 100)
    except (InvalidOperation, ValueError):
        raise PlanError("金额必须是非负数，最多两位小数")


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise PlanError("无法读取 JSON 文件，请检查路径和格式")


def write_json(path, obj, private=False):
    path = Path(path).expanduser().resolve()
    new_parent = not path.parent.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    if private and new_parent:
        os.chmod(path.parent, 0o700)
    fd, temp = tempfile.mkstemp(prefix=".meal-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(obj, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(temp, path)
        os.chmod(path, 0o600 if private else 0o644)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def validate_spec(spec):
    if not isinstance(spec, dict) or spec.get("version") != 1:
        raise PlanError("餐单 version 必须是 1")
    if not isinstance(spec.get("name"), str) or not spec["name"].strip():
        raise PlanError("餐单必须有 name")
    if set(spec) - {"version", "name", "product_names", "components", "budget_yuan", "saved_at"}:
        raise PlanError("餐单含不支持的字段；认证信息不得放入餐单")
    if not isinstance(spec.get("product_names"), list) or not 1 <= len(spec["product_names"]) <= 3 or not all(isinstance(x, str) and x.strip() for x in spec["product_names"]):
        raise PlanError("product_names 必须包含明确允许的套餐名称")
    components = spec.get("components")
    if not isinstance(components, list) or not 1 <= len(components) <= 6:
        raise PlanError("components 必须包含 1—6 个套餐组成项")
    for comp in components:
        if not isinstance(comp, dict) or not all(isinstance(comp.get(k), str) and comp[k].strip() for k in ("slot", "name")):
            raise PlanError("组成项必须有 slot 和 name")
        if set(comp) - {"slot", "name", "aliases", "alternatives", "required", "modifications"}:
            raise PlanError("组成项含不支持的条件，不能把未检查的要求当成已满足")
        for field in ("aliases", "alternatives"):
            values = comp.get(field, [])
            if not isinstance(values, list) or len(values) > 5 or not all(isinstance(x, str) and x.strip() for x in values):
                raise PlanError(field + " 必须是明确的名称列表")
        if not isinstance(comp.get("required", True), bool):
            raise PlanError("required 必须是布尔值")
        if comp.get("required", True) and comp.get("alternatives"):
            raise PlanError("必须保留的组成项不能声明 alternatives；同一餐品别名用 aliases")
        mods = comp.get("modifications", [])
        if not isinstance(mods, list):
            raise PlanError("modifications 必须是列表")
        targets = []
        for rule in mods:
            if not isinstance(rule, dict) or rule.get("action") not in ("remove", "set") or not isinstance(rule.get("target"), str) or not rule["target"].strip():
                raise PlanError("特制规则必须是 remove/set + target")
            if set(rule) - {"action", "target", "required"}:
                raise PlanError("特制规则含不支持的字段")
            if not isinstance(rule.get("required", True), bool):
                raise PlanError("特制 required 必须是布尔值")
            targets.append(norm(rule["target"]))
        if len(set(targets)) != len(targets):
            raise PlanError("同一组成项不能有重复或矛盾的特制目标")
    if "budget_yuan" in spec:
        yuan_to_fen(spec["budget_yuan"])
    return spec


def compile_modification(detail, rules):
    """Compile only observed options; never synthesize keys or silently drop a hard rule."""
    groups = detail.get("modification", {}).get("items", []) if detail.get("supportModify") is True else []
    selected, applied, omitted = {}, [], []
    for rule in rules:
        hits = [(gi, vi, v) for gi, group in enumerate(groups) for vi, v in enumerate(group.get("values", [])) if norm(v.get("name", "")) == norm(rule["target"])]
        reason = None
        if len(hits) != 1:
            reason = "未找到唯一对应的可操作选项"
        else:
            gi, vi, option = hits[0]
            if rule["action"] == "remove" and not option.get("unselectedKey"):
                reason = "该选项没有可用的移除参数"
            elif rule["action"] == "set" and not option.get("selectedKey"):
                reason = "该选项没有可用的选择参数"
            else:
                existing = selected.setdefault(gi, {})
                is_toggle = any(v.get("unselectedKey") for v in groups[gi].get("values", []))
                if not is_toggle and existing and vi not in existing:
                    raise PlanError("同一单选特制组出现冲突，需用户确认")
                existing[vi] = (rule["action"], option)
                applied.append(("移除" if rule["action"] == "remove" else "选择") + rule["target"])
        if reason:
            if rule.get("required", True):
                raise PlanError(rule["target"] + "：" + reason)
            omitted.append(rule["target"] + "：" + reason + "（保留菜单默认，待用户接受）")
    values = []
    for gi, assignments in selected.items():
        group = groups[gi]
        options = group.get("values", [])
        if any(v.get("unselectedKey") for v in options):
            selected_count = 0
            for vi, option in enumerate(options):
                action = assignments.get(vi, (None, None))[0]
                if action is None and "selectedQuantity" not in option:
                    raise PlanError("特制组缺少默认选择，不能推断其他配料的保留状态")
                count = 0 if action == "remove" else (1 if action == "set" else int(option.get("selectedQuantity", 0)))
                maximum = int(option.get("maxQuantity", 1))
                if count < int(option.get("minQuantity", 0)) or (maximum >= 0 and count > maximum):
                    raise PlanError("特制变更违反配料数量限制")
                key = option.get("selectedKey") if count else option.get("unselectedKey")
                if not key or option.get("code") is None:
                    raise PlanError("特制组参数不完整，不能安全构造")
                selected_count += count
                values.append({"code": str(option["code"]), "key": str(key), "quantity": max(count, 1)})
            if not int(group.get("minValues", 0)) <= selected_count <= int(group.get("maxValues", len(options))):
                raise PlanError("移除后违反特制组必选数量")
        else:
            for action, option in assignments.values():
                if action != "set":
                    raise PlanError("单选口味不能用 remove")
                values.append({"code": str(option["code"]), "key": str(option["selectedKey"]), "quantity": 1})
    return ({"values": values} if values else None), applied, omitted


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise PlanError("MCP 返回重定向，已停止，未向其他地址发送凭证")


class LiveClient:
    mode = "live"

    def __init__(self, record=False):
        self.token = os.environ.get("MCD_MCP_TOKEN", "").strip()
        if not self.token:
            raise PlanError("请在当前进程环境设置 MCD_MCP_TOKEN，不要将 Token 写进餐单或命令参数")
        self.headers = {"Authorization": "Bearer " + self.token, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        self.sequence, self.records = 0, []
        self.record = record
        self.opener = urllib.request.build_opener(NoRedirect())
        result = self.rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "mcd-usual-migrate", "version": "0.1.0"}})
        self.headers["MCP-Protocol-Version"] = result["protocolVersion"]
        self.rpc("notifications/initialized", notification=True)

    def rpc(self, method, params=None, notification=False):
        self.sequence += 1
        request = {"jsonrpc": "2.0", "method": method}
        if not notification:
            request["id"] = self.sequence
        if params is not None:
            request["params"] = params
        if method not in ("initialize", "notifications/initialized", "tools/list", "tools/call"):
            raise PlanError("不支持的 MCP 方法")
        if method == "tools/call" and params.get("name") not in ALLOWED:
            raise PlanError("工具不在只读白名单，已拒绝")
        req = urllib.request.Request(ENDPOINT, data=json.dumps(request).encode(), headers=self.headers)
        try:
            with self.opener.open(req, timeout=25) as response:
                sid = response.headers.get("Mcp-Session-Id")
                if sid:
                    self.headers["Mcp-Session-Id"] = sid
                raw = response.read(12_000_001)
        except urllib.error.HTTPError as error:
            raise PlanError("MCP HTTP " + str(error.code) + "；未保存错误响应或凭证")
        except (OSError, TimeoutError):
            raise PlanError("MCP 网络请求失败或超时；本轮未获得有效报价")
        if len(raw) > 12_000_000:
            raise PlanError("MCP 响应过大，停止解析")
        if notification and not raw.strip():
            return {}
        try:
            decoded = raw.decode("utf-8")
            if decoded.lstrip().startswith("{"):
                envelopes = [json.loads(decoded)]
            else:
                envelopes = [json.loads(line[5:].strip()) for line in decoded.splitlines() if line.startswith("data:") and line[5:].strip()]
            for envelope in envelopes:
                if envelope.get("id") == request.get("id"):
                    if "error" in envelope:
                        raise PlanError("MCP 返回协议错误；本轮工具调用失败")
                    return envelope["result"]
        except (ValueError, KeyError, UnicodeError):
            raise PlanError("无法解析 MCP 响应")
        if notification:
            return {}
        raise PlanError("未收到匹配请求的 MCP 响应")

    def call(self, name, arguments):
        if name not in ALLOWED:
            raise PlanError("工具不在只读白名单，已拒绝")
        result = self.rpc("tools/call", {"name": name, "arguments": arguments})
        if result.get("isError"):
            raise PlanError(name + " 调用失败")
        data = result.get("structuredContent")
        if data is None:
            for content in result.get("content", []):
                text = content.get("text", "")
                if "## Original Response" in text:
                    body = text.split("## Original Response", 1)[1].strip()
                    if body.startswith("```"):
                        body = body.split("\n", 1)[1].rsplit("```", 1)[0].strip()
                    try:
                        data = json.loads(body)
                        break
                    except ValueError:
                        pass
        if not isinstance(data, dict) or data.get("success") is not True:
            raise PlanError(name + " 未返回成功的业务数据")
        if self.record:
            clean = copy.deepcopy(data)
            if name == "query-meals" and isinstance(clean.get("data"), dict):
                clean["data"].pop("frequent", None)
            self.records.append({"tool": name, "arguments": copy.deepcopy(arguments), "response": clean})
        return data


class ReplayClient:
    mode = "recorded"

    def __init__(self, path):
        fixture = load_json(path)
        self.captured_at = fixture.get("captured_at", "未知")
        self.records = fixture["calls"]

    def call(self, name, arguments):
        if name not in ALLOWED:
            raise PlanError("工具不在只读白名单，已拒绝")
        for record in self.records:
            if record["tool"] == name and record["arguments"] == arguments:
                return copy.deepcopy(record["response"])
        raise PlanError("历史回放中无此请求，不能假造实时结果：" + name)


def payload_variants(detail, spec, limit=8):
    rounds = detail.get("rounds", [])
    if not rounds or len(rounds) != len(spec["components"]):
        raise PlanError("第一版只支持所有套餐轮次均已明确指定的固定份数组合")
    options_by_component = []
    for comp in spec["components"]:
        exact_names = {norm(x) for x in [comp["name"]] + comp.get("aliases", [])}
        alternatives = {norm(x) for x in comp.get("alternatives", [])}
        options = []
        for rd in rounds:
            if int(rd.get("quantity", 1)) != 1 or int(rd.get("minQuantity", 1)) != 1 or int(rd.get("maxQuantity", 1)) != 1:
                continue
            for choice in rd.get("choices", []):
                name = norm(choice.get("name", ""))
                if name not in exact_names and name not in alternatives:
                    continue
                # An option with maxQuantity=0 is not selectable.
                if choice.get("maxQuantity") == 0:
                    continue
                try:
                    modification, applied, omitted = compile_modification(choice, comp.get("modifications", []))
                except PlanError:
                    continue
                item = {"code": str(choice["code"]), "quantity": 1}
                if modification:
                    item["modification"] = modification
                changes = []
                if name in alternatives and name not in exact_names:
                    changes.append(comp["slot"] + "：" + comp["name"] + " → " + choice["name"])
                changes.extend(omitted)
                options.append({"round": str(rd["id"]), "item": item, "component": {"slot": comp["slot"], "requested": comp["name"], "actual": choice["name"], "applied_modifications": applied}, "changes": changes})
        if not options:
            raise PlanError(comp["slot"] + "：餐品或必须保留的特制未找到可用匹配；未自动放宽")
        options_by_component.append(options)
    variants, seen = [], set()
    combinations = 1
    for options in options_by_component:
        combinations *= len(options)
    for selections in itertools.islice(itertools.product(*options_by_component), 512):
        if len({x["round"] for x in selections}) != len(rounds):
            continue
        round_list = [{"round": x["round"], "comboItemList": [x["item"]]} for x in selections]
        key = json.dumps(round_list, sort_keys=True)
        if key in seen:
            continue
        seen.add(key)
        changes = [change for x in selections for change in x["changes"]]
        variants.append({"item": {"productCode": str(detail["code"]), "quantity": 1, "roundList": round_list}, "components": [x["component"] for x in selections], "changes": changes})
    variants.sort(key=lambda v: len(v["changes"]))
    if not variants:
        raise PlanError("组成项无法无歧义分配到不同套餐轮次")
    return variants[:limit], len(variants) > limit or combinations > 512


def compare(client, spec, stores, reservation=None, max_quotes=12):
    validate_spec(spec)
    if not 1 <= len(stores) <= 3 or not len(stores) <= max_quotes <= 24:
        raise PlanError("最多比较三家门店，核价次数须在 1—24 之间")
    if reservation:
        try:
            dt.datetime.strptime(reservation, "%Y-%m-%d %H:%M")
        except ValueError:
            raise PlanError("预约时间格式须为 yyyy-MM-dd HH:mm")
    report = {"version": 1, "mode": client.mode, "generated_at": now(), "meal_name": spec["name"], "budget_fen": yuan_to_fen(spec["budget_yuan"]) if "budget_yuan" in spec else None, "reservation": reservation, "stores": [], "plans": [], "quote_attempts": 0, "limitations": ["只比较明确允许的套餐名称及替代项；不宣称全店或全局最优", "核价成功不证明全部特制被回显或实际履约；本工具不创建订单", "未在当前菜单找到不等于永久停售，也无法判定缺货原因", "不含优惠券、随单购卡、拆单或外送；报价仅对应本轮门店和时间"]}
    if client.mode == "recorded":
        report["captured_at"] = client.captured_at
    for store in stores:
        store_quote_attempts = 0
        store_quote_budget = max_quotes // len(stores)
        status = {"store_code": store["storeCode"], "store_name": store.get("storeName", store["storeCode"]), "issues": [], "candidate_count": 0, "quoted_count": 0, "search_truncated": False}
        report["stores"].append(status)
        if store.get("businessStatus") is False and not reservation:
            status["issues"].append("查询时门店未营业；未替用户预约未来时间")
            continue
        base = {"storeCode": store["storeCode"], "beType": 1, "orderType": 1}
        if reservation:
            base["reservationDate"] = reservation
        try:
            menu_response = client.call("query-meals", base)
            menu = menu_response["data"]
            available = {str(item["code"]) for cat in menu.get("categories", []) for item in cat.get("meals", [])}
            if not available:
                raise PlanError("本次菜单没有可识别的在售商品")
            wanted = {norm(x) for x in spec["product_names"]}
            products = [(str(code), item) for code, item in menu.get("meals", {}).items() if str(code) in available and norm(item.get("name", "")) in wanted]
            if not products:
                raise PlanError("本次菜单未找到明确允许的套餐；未擅自更换主餐")
            queue = []
            for code, product in products[:3]:
                try:
                    detail = client.call("query-meal-detail", dict(base, code=code))["data"]
                    variants, truncated = payload_variants(detail, spec)
                    status["search_truncated"] |= truncated
                    for variant in variants:
                        variant["product_name"] = detail.get("name", product["name"])
                    queue.extend(variants)
                except (PlanError, KeyError, TypeError, ValueError) as error:
                    status["issues"].append(str(error) if isinstance(error, PlanError) else "餐品详情结构不兼容，未生成参数")
            status["search_truncated"] |= len(products) > 3
            queue.sort(key=lambda x: len(x["changes"]))
            status["candidate_count"] = len(queue)
            for variant in queue:
                if store_quote_attempts >= store_quote_budget:
                    status["search_truncated"] = True
                    break
                report["quote_attempts"] += 1
                store_quote_attempts += 1
                arguments = dict(base, needTableware=False, items=[variant["item"]])
                try:
                    quote = client.call("calculate-price", arguments)
                    value = quote["data"].get("price")
                    amount = Decimal(str(value))
                    if not amount.is_finite() or amount < 0 or amount != amount.to_integral_value():
                        raise PlanError("核价金额缺失或不是有效整数分")
                    price = int(amount)
                    product_list = quote["data"].get("productList", [])
                    if not any(str(p.get("productCode")) == str(variant["item"]["productCode"]) and p.get("quantity") == 1 for p in product_list):
                        raise PlanError("核价返回未确认目标套餐及数量")
                    plan = dict(variant, store_code=store["storeCode"], store_name=status["store_name"], price_fen=price, within_budget=report["budget_fen"] is None or price <= report["budget_fen"], quoted_at=quote.get("datetime", "未知"), trace_id=quote.get("traceId"), quote_request=arguments, proof="套餐及总金额已核价；特制参数已提交，响应未逐项回显，未验证履约")
                    report["plans"].append(plan)
                    status["quoted_count"] += 1
                except (PlanError, InvalidOperation, TypeError, KeyError) as error:
                    status["issues"].append(str(error) if isinstance(error, PlanError) else "核价返回结构不兼容，本方案无有效报价")
        except (PlanError, KeyError, TypeError) as error:
            status["issues"].append(str(error) if isinstance(error, PlanError) else "菜单返回结构不兼容")
    report["plans"].sort(key=lambda p: (not p["within_budget"], len(p["changes"]), p["price_fen"], p["store_code"]))
    for index, plan in enumerate(report["plans"], 1):
        plan["rank"] = index
    report["valid_plan_count"] = sum(p["within_budget"] for p in report["plans"])
    return report


def markdown(report):
    def escape(text):
        return str(text).replace("|", "／").replace("\n", " ").replace("\r", " ")
    label = "实时官方核价" if report["mode"] == "live" else "历史真实响应回放（非实时）"
    lines = ["# " + escape(report["meal_name"]) + " · 跨店比较", "", "模式：" + label, "", "生成时间：" + report["generated_at"], ""]
    if report.get("captured_at"):
        lines.extend(["历史采集时间：" + report["captured_at"], ""])
    lines += ["排序：先满足预算，再优先较少改动，最后比较价格。仅在本轮有限候选中排序。", "", "| 排名 | 门店 | 套餐 | 官方应付 | 改动 | 预算 |", "|---|---|---|---:|---|---|"]
    for p in report["plans"]:
        budget_label = "未设上限" if report["budget_fen"] is None else ("符合" if p["within_budget"] else "超出，仅供对照")
        lines.append("| {} | {} | {} | ¥{:.2f} | {} | {} |".format(p["rank"], escape(p["store_name"]), escape(p["product_name"]), p["price_fen"] / 100, escape("；".join(p["changes"]) or "餐品及要求的特制参数均保留"), budget_label))
    if not report["plans"]:
        lines += ["", "没有获得可展示的成功报价。"]
    for p in report["plans"]:
        lines.extend(["", "## 方案 " + str(p["rank"]), ""])
        for c in p["components"]:
            lines.append("- " + escape(c["slot"]) + "：" + escape(c["actual"]) + "；已提交特制：" + escape("、".join(c["applied_modifications"]) or "无"))
        lines += ["", "核价时间：" + escape(p["quoted_at"]) + "；traceId：" + escape(p.get("trace_id") or "未提供"), "", p["proof"]]
    lines += ["", "## 检查范围与未完成项", ""]
    for store in report["stores"]:
        msg = "；".join(store["issues"]) or "已完成本轮候选检查"
        if store["search_truncated"]:
            msg += "；达到候选或核价上限，搜索未穷尽"
        lines.append("- " + escape(store["store_name"]) + "：" + escape(msg))
    lines.extend(["", "## 限制", ""] + ["- " + text for text in report["limitations"]])
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=os.environ.get("MCD_MEAL_DB", ".mcd-private/meals.json"), help="本地私有餐单库")
    sub = parser.add_subparsers(dest="command", required=True)
    save = sub.add_parser("save", help="保存用户已确认的结构化餐单")
    save.add_argument("--spec", required=True)
    save.add_argument("--confirmed", action="store_true", help="仅在用户已确认餐单和取舍规则时使用")
    save.add_argument("--replace", action="store_true")
    sub.add_parser("list", help="查看本地餐单")
    check = sub.add_parser("compare", help="查询与核价；不创建订单")
    check.add_argument("--meal", required=True)
    check.add_argument("--city")
    check.add_argument("--keyword")
    check.add_argument("--stores", nargs="+", help="最多三个官方 storeCode；省略时选择查询结果中营业的前三家")
    check.add_argument("--reservation")
    check.add_argument("--max-quotes", type=int, default=12)
    source = check.add_mutually_exclusive_group(required=True)
    source.add_argument("--live", action="store_true")
    source.add_argument("--replay")
    check.add_argument("--out", required=True, help="JSON 结果，旁边自动生成同名 Markdown")
    check.add_argument("--record", help="可选，仅保存本次公开门店与核价调用用于离线回放，不含认证头")
    args = parser.parse_args()
    try:
        if args.command == "save":
            if not args.confirmed:
                raise PlanError("先向用户展示餐单、必须保留项及允许调整项；确认后才保存")
            spec = validate_spec(load_json(args.spec))
            db = load_json(args.db) if Path(args.db).exists() else {"version": 1, "meals": {}}
            if spec["name"] in db["meals"] and not args.replace:
                raise PlanError("同名餐单已存在；确认替换后使用 --replace")
            db["meals"][spec["name"]] = dict(spec, saved_at=now())
            write_json(args.db, db, private=True)
            print(json.dumps({"saved": spec["name"], "db": str(Path(args.db).resolve())}, ensure_ascii=False))
        elif args.command == "list":
            db = load_json(args.db)
            print(json.dumps({"meals": list(db["meals"].values())}, ensure_ascii=False, indent=2))
        else:
            db = load_json(args.db)
            if args.meal not in db["meals"]:
                raise PlanError("本地餐单不存在；先保存并确认餐单")
            if args.record and not args.live:
                raise PlanError("--record 只用于真实调用")
            if args.stores and (len(args.stores) > 3 or len(set(args.stores)) != len(args.stores)):
                raise PlanError("门店编码须为最多三个不重复值")
            if bool(args.city) != bool(args.keyword):
                raise PlanError("city 和 keyword 必须一起填写")
            client = LiveClient(record=bool(args.record)) if args.live else ReplayClient(args.replay)
            if args.city:
                response = client.call("query-nearby-stores", {"beType": 1, "searchType": 2, "city": args.city, "keyword": args.keyword})
                nearby = response["data"]
                if not isinstance(nearby, list):
                    raise PlanError("门店查询未返回预期列表")
                if args.stores:
                    lookup = {str(s["storeCode"]): s for s in nearby}
                    if any(s not in lookup for s in args.stores):
                        raise PlanError("指定门店不在本轮查询结果中，需核实城市或关键词")
                    stores = [lookup[s] for s in args.stores]
                else:
                    stores = [s for s in nearby if s.get("businessStatus") is True or args.reservation][:3]
            elif args.stores:
                stores = [{"storeCode": s} for s in args.stores]
            else:
                raise PlanError("请提供 city + keyword，或明确门店编码")
            if not stores:
                raise PlanError("没有找到可检查门店；不自动预约未来时间")
            report = compare(client, db["meals"][args.meal], stores, args.reservation, args.max_quotes)
            write_json(args.out, report, private=True)
            md_path = Path(args.out).with_suffix(".md")
            md_path.write_text(markdown(report), encoding="utf-8")
            os.chmod(md_path, 0o600)
            if args.record:
                write_json(args.record, {"version": 1, "captured_at": now(), "calls": client.records}, private=True)
            print(json.dumps({"mode": report["mode"], "valid_plans": report["valid_plan_count"], "quote_attempts": report["quote_attempts"], "result": str(Path(args.out).resolve()), "markdown": str(md_path.resolve())}, ensure_ascii=False))
            return 0 if report["valid_plan_count"] else 2
        return 0
    except (PlanError, KeyError, TypeError, ValueError) as error:
        print(json.dumps({"error": str(error) if isinstance(error, PlanError) else "数据结构或格式异常，未生成有效结果"}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

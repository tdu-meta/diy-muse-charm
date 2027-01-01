"""Map simulated evidence to the unchanged item 52 checker for cross-validation."""

from assess import events


def projection(case, verdict, rows, markers):
    main = verdict["turns"][0]

    def map_turn(turn, name, kind):
        task, result, route = (turn[key] for key in ("task_id", "result_id", "endpoint_id"))
        projected = []

        def push(at, event, task_id=task, **fields):
            projected.append({"ms": at, "event": event, "task_id": task_id, **fields})

        push(turn["speech_end_tick"], "speech_end")
        for raw in rows:
            if raw.get("intent_id") != turn["intent_id"]:
                continue
            tick, event = raw["tick"], raw["event"]
            if raw["source"] == "upstream" and event == "execution_started":
                push(tick, "backend_start", operation=raw["execution_id"])
            if raw["source"] == "upstream" and event == "effect_committed":
                push(tick, "effect_committed", effect=raw["effect_id"])
            if (raw["source"] == "upstream" and event == "execution_done"
                    and raw["task_id"] == task):
                push(tick, "backend_done", result=result, token=raw["token"],
                     operation=raw["execution_id"])
            if raw["source"] == "conversation" and event == "result_written":
                push(tick, "session_append", result=result, token=raw["token"])
            if raw["source"] == "endpoint" and event == "app_receipt":
                push(tick, "front_ack", result=result, endpoint=raw["issuer_endpoint"])
            if raw["source"] == "operator" and event == "voice_channel_ready":
                push(tick, "channel_ready")
            if raw["source"] == "transport" and event in ("disconnect", "connect"):
                push(tick, "disconnect" if event == "disconnect" else "reconnect")

        if kind == "reconnect":
            replay = next(row for row in events(rows, "transport", "result_send")
                          if row["task_id"] == task and row["delivered"] and row["attempt"] > 1)
            push(replay["tick"], "result_replay", attempt=replay["attempt"])

        for capture in turn["captures"]:
            if capture["present_signal"]:
                token = next((word for word, hashes in markers["frame_sha256"].items()
                              if hashes == capture["frame_sha256"]), None)
                push(capture["first_frame_tick"], "audible", task_id=capture["actual_task_id"],
                     id=capture["actual_result_id"], token=token, endpoint=capture["endpoint"],
                     complete=token is not None)

        if kind == "concurrent":
            followup = verdict["turns"][1]
            push(followup["speech_end_tick"], "followup_end")
            push(followup["first_matching_frame_tick"], "audible", id="followup:" + task,
                 token=followup["expected_token"], endpoint=followup["endpoint_id"], complete=True)

        closed, = [row for row in events(rows, "operator", "observation_window_closed")
                   if row["task_id"] == task]
        if closed["receipt_observed"] and turn["app_receipt_count"] == 0:
            push(closed["tick"], "ack_timeout", result=result, endpoint=route)
        push(closed["tick"], "window_closed", audio_observed=turn["capture_available"],
             journal_observed=closed["journal_observed"])
        return {
            "name": name, "kind": kind, "task": task, "result": result, "route": route,
            "expected_token": turn["expected_token"], "events": sorted(projected, key=lambda e: e["ms"]),
            "want": {"status": verdict["status"], "execution_count": turn["execution_count"],
                     "effect_count": turn["effect_count"]},
        }

    output = [map_turn(main, case.name, case.kind)]
    if case.kind == "short":
        output.append(map_turn(verdict["turns"][1], f"{case.name}:second", "short"))
    return output

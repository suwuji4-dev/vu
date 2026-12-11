extends RefCounted

signal action_applied(action: String)

var legal_actions := ["pass", "place"]
var turn := 0


func submit(action: String, expected_turn: int) -> bool:
	if expected_turn != turn or action not in legal_actions:
		return false
	turn += 1
	action_applied.emit(action)
	return true

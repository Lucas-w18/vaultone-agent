

def test_a_mind_is_not_told_it_is_an_operations_agent_and_everyone_gets_the_date():
    from datetime import date

    from harness.prompt import build_system_prompt
    worker, mind = build_system_prompt("/w"), build_system_prompt("/m", mind=True)
    assert "operations agent" in worker and "operations agent" not in mind and "not a worker" in mind
    assert date.today().isoformat() in worker and date.today().isoformat() in mind

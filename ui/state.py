"""Явный конечный автомат (FSM) состояния обхода и вычисления доступности действий UI."""
from dataclasses import dataclass
from enum import Enum


class BypassState(Enum):
    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    SERVICE = "service"
    SEARCHING = "searching"
    RECOVERING = "recovering"
    STOPPING = "stopping"


@dataclass(frozen=True)
class ActionAvailability:
    state: BypassState
    start_enabled: bool
    stop_enabled: bool
    service_actions_enabled: bool


def compute_bypass_state(
    *,
    running: bool,
    svc_running: bool,
    auto_running: bool,
    start_busy: bool,
    stop_busy: bool,
    recovery_busy: bool,
    desired: str,
) -> BypassState:
    if stop_busy:
        return BypassState.STOPPING
    if auto_running:
        return BypassState.SEARCHING
    if recovery_busy:
        return BypassState.RECOVERING
    if start_busy:
        return BypassState.STARTING
    if svc_running:
        return BypassState.SERVICE
    if running:
        return BypassState.RUNNING
    if desired != "stopped":
        return BypassState.STARTING
    return BypassState.STOPPED


def compute_action_availability(
    *,
    running: bool,
    svc_running: bool,
    auto_running: bool,
    start_busy: bool,
    stop_busy: bool,
    recovery_busy: bool,
    svc_busy: bool,
    desired: str,
) -> ActionAvailability:
    state = compute_bypass_state(
        running=running,
        svc_running=svc_running,
        auto_running=auto_running,
        start_busy=start_busy,
        stop_busy=stop_busy,
        recovery_busy=recovery_busy,
        desired=desired,
    )
    busy = auto_running or stop_busy or start_busy
    start_enabled = (not running) and (not busy)
    can_stop = running or auto_running or start_busy or (desired != "stopped")
    stop_enabled = can_stop and (not stop_busy)
    service_actions_enabled = not (auto_running or stop_busy or start_busy or svc_busy)
    return ActionAvailability(
        state=state,
        start_enabled=start_enabled,
        stop_enabled=stop_enabled,
        service_actions_enabled=service_actions_enabled,
    )

"""Symbolic, non-executable transition plans for offline review."""
from dataclasses import asdict
from .models import ObstacleEnvelope, TransitionPolicy
from .parser import ValidationError

STEPS = ('finish_deposition', 'synchronize', 'retract_existing_state', 'raise_to_clearance',
         'move_to_parking', 'manual_fabric_reposition', 'confirm_alignment_and_clearance',
         'reconcile_modal_and_thermal_state', 'approach_next_body_entry', 'resume_body')


def symbolic_transition(config):
    if not isinstance(config, dict) or config.get('physically_verified') is not False:
        raise ValidationError('transition must explicitly declare physically_verified false')
    data = dict(config)
    obstacle = data.pop('obstacle_envelope', None)
    try:
        if obstacle is not None and not isinstance(obstacle, dict):
            raise ValueError('obstacle envelope must be an object')
        envelope = ObstacleEnvelope(**obstacle) if obstacle is not None else ObstacleEnvelope()
        policy = TransitionPolicy(obstacle_envelope=envelope, **data)
    except (TypeError, ValueError) as exc:
        raise ValidationError('invalid transition: %s' % exc) from exc
    return {'policy': asdict(policy), 'steps': list(STEPS), 'executable': False,
            'planning_complete': False, 'live_execution_eligible': False}

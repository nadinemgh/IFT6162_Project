"""Exact differentiable aggregate Ottawa physics (SI units), no projection."""
import jax.numpy as jnp


def transition(storage_m3, release_m3_s, inflow_m3_s, duration_seconds):
    return storage_m3 + duration_seconds * (inflow_m3_s - release_m3_s)


def rollout(initial_storage_m3, release_m3_s, inflow_m3_s, duration_seconds,
            routing_matrix, in_transit_m3_s, background_m3_s, ontario_m3_s):
    end = initial_storage_m3 + jnp.cumsum(duration_seconds * (inflow_m3_s - release_m3_s))
    storage = jnp.concatenate((jnp.reshape(initial_storage_m3, (1,)), end))
    arrivals = routing_matrix @ release_m3_s + in_transit_m3_s
    slon = arrivals + background_m3_s
    return storage, arrivals, slon, ontario_m3_s + slon

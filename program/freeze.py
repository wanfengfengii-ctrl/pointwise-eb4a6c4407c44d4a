from dataclasses import asdict

from program.sequence import build_source_sequence


def freeze_program(store, program_id, segments):
    with store.database.transaction(write=True) as connection:
        sources = build_source_sequence(segments, lambda key: store.load_clip(key, connection))
        store.insert_manifest(program_id, sources, connection)
    return {'program_id': program_id, 'sources': [asdict(source) for source in sources]}

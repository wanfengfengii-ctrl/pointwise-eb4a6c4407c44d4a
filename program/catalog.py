class ProgramCatalog:
    def __init__(self, store):
        self.store = store

    def get_program(self, program_id):
        sources = self.store.load_manifest(program_id)
        if sources is None:
            raise KeyError(f'unknown program: {program_id}')
        return sources

    def get_source(self, program_id, source_no):
        sources = self.get_program(program_id)
        if not 1 <= source_no <= len(sources):
            raise KeyError(f'unknown source {source_no} in {program_id}')
        return sources[source_no - 1]

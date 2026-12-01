def _device_classes():
    from shared_air_device import DeviceReplyLost, SpeakerCommand
    return DeviceReplyLost, SpeakerCommand


class AirConflict(RuntimeError):
    pass


def _overlaps(start_a, end_a, start_b, end_b):
    # Half-open intervals must never overlap on the shared speaker.
    return start_a < end_b and start_b < end_a


class SharedAirService:
    def __init__(self, catalog, air_store, feeds, get_speaker):
        self.catalog = catalog
        self.air_store = air_store
        self.feeds = feeds
        self.get_speaker = get_speaker

    # --- response bodies ------------------------------------------------

    @staticmethod
    def _base(operation):
        return {'program_id': operation.program_id, 'feed': operation.feed,
                'source_no': operation.source_no, 'status': operation.status}

    def _body(self, operation):
        body = self._base(operation)
        if operation.status == 'played':
            body.update({
                'operation_id': operation.operation_id,
                'device_receipt_id': operation.device_receipt_id,
                'start_tick': operation.start_tick,
                'end_tick': operation.end_tick,
                'duration': operation.end_tick - operation.start_tick,
                'content': operation.content,
            })
        return body

    # --- road-side effects ----------------------------------------------

    def _commit_road_played(self, operation, device_result):
        feed = self.feeds[operation.feed]
        slot = feed.lineup.find_slot(operation.program_id, operation.source_no)
        if slot is None:
            return
        with feed.receipts.database.transaction(write=True) as connection:
            feed.receipts.commit_device(slot, operation, connection)

    def _commit_road_missed(self, operation):
        feed = self.feeds[operation.feed]
        slot = feed.lineup.find_slot(operation.program_id, operation.source_no)
        if slot is None:
            return
        with feed.lineup.database.transaction(write=True) as connection:
            feed.lineup.settle_slot(slot, connection)

    # --- device reconciliation ------------------------------------------

    def _refresh(self, operation):
        """Reconcile a stored operation against the device, persisting any terminal fact."""
        if operation.status in ('played', 'missed'):
            return operation
        result = self.get_speaker().lookup(operation.operation_id)
        state = result.get('status')
        if state == 'played':
            return self._finalize_played(operation, result)
        if state == 'expired':
            return self._finalize_missed(operation)
        return operation

    def _finalize_played(self, operation, result):
        from air.store import AirOperation
        played = AirOperation(
            operation.operation_id, operation.program_id, operation.feed, operation.source_no,
            operation.request_tick, operation.duration, operation.content, 'played',
            result['device_receipt_id'], result['start_tick'], result['end_tick'],
        )
        with self.air_store.database.transaction(write=True) as connection:
            self.air_store.save_operation(played, connection)
        self._commit_road_played(played, result)
        return played

    def _finalize_missed(self, operation):
        from air.store import AirOperation
        missed = AirOperation(
            operation.operation_id, operation.program_id, operation.feed, operation.source_no,
            operation.request_tick, operation.duration, operation.content, 'missed',
            None, None, None,
        )
        with self.air_store.database.transaction(write=True) as connection:
            self.air_store.save_operation(missed, connection)
        self._commit_road_missed(missed)
        return missed

    # --- requests --------------------------------------------------------

    def request(self, program_id, feed_name, operation_id):
        source = self.catalog.get_source(program_id, 1)
        if not self.air_store.is_trial(program_id):
            raise AirConflict(f'program is not a shared-air trial: {program_id}')
        feed = self.feeds[feed_name]
        slot = feed.lineup.find_slot(program_id, 1)
        if slot is None:
            raise AirConflict('trial slot is not installed')
        if feed.queue.load(slot) is None:
            raise AirConflict('trial slot is not queued for playback')
        installation = feed.lineup.get_installation(program_id)
        earliest = slot.start_tick
        latest = installation.latest_tick

        existing = self.air_store.get_operation(operation_id)
        if existing is not None:
            identity = (existing.program_id, existing.feed, existing.source_no)
            if identity != (program_id, feed_name, 1):
                raise AirConflict(f'operation already bound: {operation_id}')
            refreshed = self._refresh(existing)
            return self._terminal_code(refreshed), self._body(refreshed)

        # A program slot has at most one real airing per feed; a terminal slot never re-opens.
        # Reconcile every active operation with the device before deciding conflicts.
        with self.air_store.database.transaction() as connection:
            active_ops = self.air_store.active_operations(connection)
        refreshed_ops = [self._refresh(other) for other in active_ops]
        active = next((op for op in refreshed_ops
                       if op.program_id == program_id and op.feed == feed_name), None)
        if active is not None:
            if active.status == 'played':
                raise AirConflict('the trial slot already has a device playback')
            if active.status == 'missed':
                raise AirConflict('the trial slot already closed as missed')
        blocking_pending = active

        tick = self.get_speaker().now()
        if tick < earliest or tick > latest:
            raise AirConflict('request tick is outside the shared-air window')

        candidate_start, candidate_end = tick, tick + source.duration
        for other in refreshed_ops:
            if other.status == 'played' and _overlaps(
                    candidate_start, candidate_end, other.start_tick, other.end_tick):
                raise AirConflict('shared speaker interval is already occupied')
            if other.status == 'pending' and blocking_pending is None and _overlaps(
                    candidate_start, candidate_end, *other.window):
                blocking_pending = other

        if blocking_pending is not None:
            return 202, self._base(blocking_pending)

        from air.store import AirOperation
        operation = AirOperation(
            operation_id, program_id, feed_name, 1, tick, source.duration,
            source.content, 'pending', None, None, None,
        )
        with self.air_store.database.transaction(write=True) as connection:
            self.air_store.save_operation(operation, connection)

        DeviceReplyLost, SpeakerCommand = _device_classes()
        command = SpeakerCommand(operation_id, program_id, feed_name, 1, tick,
                                 source.duration, source.content)
        try:
            result = self.get_speaker().submit(command)
        except DeviceReplyLost:
            result = {'status': 'unknown'}
        state = result.get('status')
        if state == 'played':
            operation = self._finalize_played(operation, result)
            return 200, self._body(operation)
        if state == 'expired':
            operation = self._finalize_missed(operation)
            return 200, self._body(operation)
        return 202, self._body(operation)

    @staticmethod
    def _terminal_code(operation):
        return 200 if operation.status in ('played', 'missed') else 202

    # --- queries ---------------------------------------------------------

    def status(self, program_id, feed_name):
        self.catalog.get_program(program_id)
        if not self.air_store.is_trial(program_id):
            raise KeyError(f'not a shared-air trial: {program_id}')
        feed = self.feeds[feed_name]
        slot = feed.lineup.find_slot(program_id, 1)
        if slot is None:
            raise KeyError(f'trial slot is not installed on {feed_name}')
        with self.air_store.database.transaction() as connection:
            operation = self.air_store.latest_operation(program_id, feed_name, connection)
        if operation is None:
            return {'program_id': program_id, 'feed': feed_name,
                    'source_no': 1, 'status': 'waiting'}
        operation = self._refresh(operation)
        return self._body(operation)

import 'dart:async';

import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import 'package:smart_vending_app/features/sessions/data/models/open_cabinet_session_model.dart';

class SessionActiveScreen extends StatefulWidget {
  final OpenCabinetSessionModel session;

  const SessionActiveScreen({super.key, required this.session});

  @override
  State<SessionActiveScreen> createState() => _SessionActiveScreenState();
}

class _SessionActiveScreenState extends State<SessionActiveScreen> {
  late Timer _timer;
  late int _elapsedSeconds;

  @override
  void initState() {
    super.initState();
    _elapsedSeconds = _calculateElapsedSeconds();
    _timer = Timer.periodic(const Duration(seconds: 1), (_) {
      setState(() => _elapsedSeconds = _calculateElapsedSeconds());
    });
  }

  @override
  void dispose() {
    _timer.cancel();
    super.dispose();
  }

  int _calculateElapsedSeconds() {
    final elapsed = DateTime.now().difference(widget.session.openedAt);
    return elapsed.inSeconds < 0 ? 0 : elapsed.inSeconds;
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final shortSessionId = widget.session.sessionId.length <= 8
        ? widget.session.sessionId
        : widget.session.sessionId.substring(0, 8);

    return Scaffold(
      appBar: AppBar(title: const Text('Active Session')),
      body: SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const Spacer(),
              Icon(Icons.lock_open, size: 88, color: theme.colorScheme.primary),
              const SizedBox(height: 24),
              Text(
                'Cabinet is open',
                textAlign: TextAlign.center,
                style: theme.textTheme.headlineMedium?.copyWith(
                  fontWeight: FontWeight.w800,
                ),
              ),
              const SizedBox(height: 20),
              Text(
                'Session $shortSessionId',
                textAlign: TextAlign.center,
                style: theme.textTheme.titleMedium?.copyWith(
                  color: theme.colorScheme.onSurfaceVariant,
                ),
              ),
              const SizedBox(height: 12),
              Text(
                '${_elapsedSeconds}s',
                textAlign: TextAlign.center,
                style: theme.textTheme.displaySmall?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
              const Spacer(),
              SizedBox(
                height: 54,
                child: OutlinedButton.icon(
                  onPressed: () => context.pop(),
                  icon: const Icon(Icons.close),
                  label: const Text('Close session'),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

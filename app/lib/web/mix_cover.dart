import 'package:flutter/material.dart';

import 'design_system.dart';

class MixCoverDesign {
  const MixCoverDesign(this.asset, this.heading, {this.number, this.caption});

  final String asset, heading;
  final String? number, caption;

  // Existing shared R2 assets, independent of the tracks in this edition.
  static const _covers = {
    '2000s': 'c55bb3091fa9e7e45857779b4b9347e3',
    'alternative rock': '24fe0730d862c0f21564217856beafce',
    'classic rock': '5b24607831f7736cea7edb8e4b6caf27',
    'electronic': '79824fc22b80092e10bbd63f8fc8db29',
    'electropop': '23360ccc02888577276f57898f0157c5',
    'k-pop': 'e2b83f8b717f7010233f765d4a3ff21e',
    'pop': '38b07e404fd33c6d2af98019648a7850',
    'progressive rock': 'b0c4e2fab0c8277fc2d47bf7d50b9686',
    'r&b': 'fac80bfa2a00e394ed816eb0d7d7f5e0',
    'rap': '9ba5dba1e84db0889e2f79c6a60c983b',
    'rock': 'e7def0ac0c78cb2c8ecac3fe05ddc12b',
  };

  static String? sharedUrl(Map<String, dynamic> item) {
    if ('${item['id']}'.startsWith('home-chart:')) return null;
    for (final raw in [item['mix_theme_tag'], item['mix_theme'], item['title']]) {
      if (raw is! String) continue;
      final key = raw.trim().toLowerCase().replaceFirst(RegExp(r' mix$'), '');
      final token = _covers[switch (key) {
        'hip-hop' || 'hip hop' => 'rap',
        'rnb' => 'r&b',
        'in rotation' => 'electropop',
        'discovery' => 'progressive rock',
        'quiet picks' => 'electronic',
        _ => key,
      }];
      if (token != null) return '/entity_artwork/$token?size=384';
    }
    return null;
  }

  static const _genres = {
    'rock': 'rock',
    'electronic': 'electronic',
    'pop': 'pop',
    'classic rock': 'classic-rock',
    'alternative rock': 'alternative-rock',
    'indie rock': 'indie-rock',
    'metal': 'metal',
    'rnb': 'rnb',
  };
  static final _trendingPrefix = RegExp(r'^Trending in (?:the )?');
  static final _topPrefix = RegExp(r'^Top 100\s*·\s*');

  static MixCoverDesign? fromItem(Map<String, dynamic> item) {
    final id = item['id'];
    final title = item['title'];
    if (title is! String || title.trim().isEmpty) return null;
    if (id is String && id.startsWith('home-chart:')) {
      final chart = id.split(':');
      if (chart.length != 3) return null;
      return switch (chart[1]) {
        'youtube' => MixCoverDesign('trending', 'Trending',
            caption: title.replaceFirst(_trendingPrefix, '')),
        'apple' => MixCoverDesign('top-100', 'Top',
            number: '100', caption: title.replaceFirst(_topPrefix, '')),
        'youtube_daily' => const MixCoverDesign('global-videos', 'Top Videos',
            caption: 'Daily · Global'),
        'listenbrainz_week' => const MixCoverDesign('weekly-global', 'Top Songs',
            caption: 'Weekly · Global'),
        _ => null,
      };
    }
    final genre = item['mix_theme_tag'];
    final asset = genre is String ? _genres[genre.trim().toLowerCase()] : null;
    if (asset == null || item['mix_concept_id'] is! String) return null;
    final era = item['mix_theme_era'];
    if (era is int && title.startsWith('${era}s ')) {
      return MixCoverDesign(asset, title.substring('${era}s '.length),
          caption: '${era}s');
    }
    return MixCoverDesign(asset, title);
  }
}

/// The shelf supplies the accessible title. The cover can scale independently
/// of the surrounding text, and its graphic gives way to the usual artwork on
/// a missing asset.
class EditorialMixCover extends StatelessWidget {
  const EditorialMixCover({
    super.key,
    required this.design,
    required this.size,
    required this.fallback,
  });

  final MixCoverDesign design;
  final double size;
  final WidgetBuilder fallback;

  @override
  Widget build(BuildContext context) => ClipRRect(
        borderRadius: NeatieDesign.thumbnailFrame,
        child: ExcludeSemantics(
          child: Image.asset(
            'assets/mix_covers/${design.asset}.webp',
            width: size,
            height: size,
            fit: BoxFit.cover,
            frameBuilder: (_, image, __, ___) => _compose(image),
            errorBuilder: (context, error, stack) => fallback(context),
          ),
        ),
      );

  Widget _compose(Widget image) {
    final caption = design.caption;
    final number = design.number;
    final inset = size * .085;
    return SizedBox.square(
      dimension: size,
      child: Stack(fit: StackFit.expand, children: [
        const ColoredBox(color: NeatieDesign.surface),
        image,
        const DecoratedBox(
          decoration: BoxDecoration(
            gradient: LinearGradient(
              begin: Alignment.centerLeft,
              end: Alignment.centerRight,
              colors: [Color(0xb8151615), Color(0x75151615), Color(0x00151615)],
              stops: [0, .56, 1],
            ),
          ),
        ),
        Positioned(
          left: inset,
          top: inset,
          child: Text.rich(
            const TextSpan(text: 'neatie', children: [
              TextSpan(text: '.', style: TextStyle(color: NeatieDesign.accent)),
            ]),
            textScaler: TextScaler.noScaling,
            style: _type(size * .068),
          ),
        ),
        Positioned(
          left: inset,
          right: inset,
          top: size * (number == null ? .36 : .31),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(design.heading,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  textScaler: TextScaler.noScaling,
                  style: _type(size * .15)),
              if (number != null)
                Text(number,
                    textScaler: TextScaler.noScaling,
                    style: _type(size * .25)),
            ],
          ),
        ),
        if (caption != null)
          Positioned(
            left: inset,
            right: inset,
            bottom: inset,
            child: Text(
              caption.toUpperCase(),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              textScaler: TextScaler.noScaling,
              style: _type(size * .055).copyWith(letterSpacing: size * .005),
            ),
          ),
      ]),
    );
  }

  TextStyle _type(double points) => TextStyle(
        color: NeatieDesign.ink,
        fontFamily: 'NeatieSans',
        fontSize: points,
        letterSpacing: -points * .065,
        height: .98,
        fontWeight: FontWeight.w800,
      );
}

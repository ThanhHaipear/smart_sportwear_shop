set role catalog_owner;
set search_path = catalog, pg_catalog;

-- Restore audience metadata omitted when the two versioned catalog manifests
-- were copied from the legacy catalog. Preserve administrator-entered values.
update products p
   set attributes = p.attributes || jsonb_build_object('gender', source.gender),
       version = p.version + 1,
       updated_at = current_timestamp
  from (values
    ('ao-chay-bo-nam-aero-navy', 'MEN'),
    ('ao-tank-chay-bo-nu-coral-flow', 'WOMEN'),
    ('ao-chay-bo-dai-tay-uni-cloud', 'UNISEX'),
    ('ao-tap-bong-da-nam-blaze-red', 'MEN'),
    ('ao-tap-bong-da-nu-royal-motion', 'WOMEN'),
    ('ao-giu-nhiet-bong-da-uni-core', 'UNISEX'),
    ('ao-khoac-chay-bo-nu-violet-air', 'WOMEN'),
    ('ao-gio-chay-bo-nam-orange-pace', 'MEN'),
    ('quan-short-chay-bo-nam-swift-black', 'MEN'),
    ('quan-legging-chay-bo-nu-navy-flex', 'WOMEN'),
    ('quan-jogger-the-thao-uni-motion', 'UNISEX'),
    ('quan-bong-da-nam-royal-kick', 'MEN'),
    ('quan-tap-bong-da-nu-black-drive', 'WOMEN'),
    ('quan-track-chay-bo-uni-forest', 'UNISEX'),
    ('giay-chay-bo-nam-cobalt-ride', 'MEN'),
    ('giay-chay-bo-nu-coral-cloud', 'WOMEN'),
    ('giay-chay-bo-uni-pure-step', 'UNISEX'),
    ('giay-da-bong-nam-turf-shadow', 'MEN'),
    ('giay-da-bong-nu-turf-spark', 'WOMEN'),
    ('giay-futsal-uni-red-court', 'UNISEX'),
    ('bo-bong-da-nam-crimson-unity', 'MEN'),
    ('bo-bong-da-nu-royal-wave', 'WOMEN'),
    ('bo-bong-da-uni-forest-line', 'UNISEX'),
    ('bo-bong-da-nam-black-gold', 'MEN'),
    ('bo-bong-da-nu-violet-star', 'WOMEN'),
    ('bo-bong-da-uni-orange-pulse', 'UNISEX'),
    ('binh-nuoc-the-thao-black-flow-750ml', 'UNISEX'),
    ('bang-tay-the-thao-royal-pair', 'UNISEX'),
    ('tat-bong-da-white-match', 'UNISEX'),
    ('op-bao-ve-ong-dong-red-guard', 'UNISEX'),
    ('ao-dau-argentina-2026-home-jm8396', 'MEN'),
    ('ao-dau-bi-2026-home-jm8381', 'MEN'),
    ('ao-dau-duc-nu-2026-home-jz4559', 'WOMEN'),
    ('ao-dau-brazil-2026-home-if7054-724', 'MEN'),
    ('ao-dau-phap-2026-home-ib5300-480', 'MEN'),
    ('ao-dau-anh-2026-home-ib5290-100', 'MEN')
  ) as source(slug, gender)
 where p.slug = source.slug
   and coalesce(btrim(p.attributes->>'gender'), '') = '';

reset role;

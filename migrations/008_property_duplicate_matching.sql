-- Canonical address matching for duplicate suggestions.
-- Apply explicitly after migrations 001-007; never run automatically.

-- Rebuild the indexed key from the original address so legacy rows receive
-- the same street-type normalization as newly written rows.
UPDATE properties
SET normalized_address = regexp_replace(
    regexp_replace(
        lower(replace(address, 'ё', 'е')),
        '[^0-9a-zа-я]+', ' ', 'g'
    ),
    '(^| )(улица|ул|проспект|пр т|прт|пр|переулок|пер|шоссе|ш|бульвар|б р|бр|дом|д|набережная|наб|микрорайон|мкр|площадь|пл|проезд)( |$)',
    ' ', 'g'
)
WHERE address IS NOT NULL
  AND btrim(address) <> '';

UPDATE properties
SET normalized_address = regexp_replace(normalized_address, '[^0-9a-zа-я]', '', 'g')
WHERE normalized_address IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_properties_normalized_address_active
    ON properties(normalized_address, updated_at DESC)
    WHERE status = 'active' AND normalized_address IS NOT NULL;
